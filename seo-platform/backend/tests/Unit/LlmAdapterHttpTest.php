<?php

namespace Tests\Unit;

use App\Support\AiChatLlm;
use App\Support\Pipeline\LlmAdapter;
use PHPUnit\Framework\TestCase;

/**
 * The real HTTP path of LlmAdapter (no injected fetcher), against a local
 * `php -S` server that plays an OpenAI-compatible endpoint. The other AI
 * tests inject a fetcher, which hid a bug where every real reply was
 * dropped: httpPost returned only the message content and the envelope
 * lookup then found no "choices".
 */
class LlmAdapterHttpTest extends TestCase
{
    private static $proc = null;

    private static int $port = 0;

    private static string $dir = '';

    public static function setUpBeforeClass(): void
    {
        self::$dir = sys_get_temp_dir().'/llm-http-test-'.bin2hex(random_bytes(4));
        mkdir(self::$dir);
        file_put_contents(self::$dir.'/router.php', <<<'PHP'
<?php
$path = parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH);
header('Content-Type: application/json');
if (str_starts_with($path, '/ok/')) {
    $patch = ['title' => 'Invoice for Ali Traders', 'category' => 'invoice'];
    echo json_encode(['choices' => [['message' => ['role' => 'assistant', 'content' => "```json\n".json_encode($patch)."\n```"]]]]);
} elseif (str_starts_with($path, '/prose/')) {
    echo json_encode(['choices' => [['message' => ['role' => 'assistant', 'content' => 'Sure, here you go.']]]]);
} else {
    $code = (int) explode('/', trim($path, '/'))[0];
    http_response_code($code);
    $auth = $_SERVER['HTTP_AUTHORIZATION'] ?? '';
    echo json_encode(['error' => ['code' => $code, 'message' => 'Provider says no. '.$auth]]);
}
PHP);
        self::$port = 0;
        $sock = stream_socket_server('tcp://127.0.0.1:0');
        self::$port = (int) substr(strrchr(stream_socket_get_name($sock, false), ':'), 1);
        fclose($sock);
        self::$proc = proc_open(
            [PHP_BINARY, '-S', '127.0.0.1:'.self::$port, self::$dir.'/router.php'],
            [1 => ['file', '/dev/null', 'w'], 2 => ['file', '/dev/null', 'w']],
            $pipes
        );
        for ($i = 0; $i < 50; $i++) {
            $c = @fsockopen('127.0.0.1', self::$port);
            if ($c) { fclose($c); return; }
            usleep(100000);
        }
    }

    public static function tearDownAfterClass(): void
    {
        if (self::$proc) { proc_terminate(self::$proc); proc_close(self::$proc); }
        @unlink(self::$dir.'/router.php');
        @rmdir(self::$dir);
    }

    private function adapter(string $prefix): LlmAdapter
    {
        return new LlmAdapter('http://127.0.0.1:'.self::$port.'/'.$prefix.'/v1', 'secret-key-123', 'gemini-3.6-flash');
    }

    public function test_real_http_reply_is_parsed_not_dropped(): void
    {
        $llm = $this->adapter('ok');
        $out = $llm->completeJson('system', 'user');
        $this->assertSame(['title' => 'Invoice for Ali Traders', 'category' => 'invoice'], $out);
        $this->assertNull($llm->lastError());
    }

    public function test_http_errors_give_a_reason_without_the_key(): void
    {
        foreach ([401 => 'AI_API_KEY', 404 => "model 'gemini-3.6-flash'", 429 => 'quota'] as $code => $hint) {
            $llm = $this->adapter((string) $code);
            $this->assertNull($llm->completeJson('system', 'user'));
            $err = (string) $llm->lastError();
            $this->assertStringContainsString("HTTP {$code}", $err);
            $this->assertStringContainsString($hint, $err);
            $this->assertStringContainsString('Provider says no', $err);
            $this->assertStringNotContainsString('secret-key-123', $err);
        }
    }

    public function test_non_json_reply_is_reported(): void
    {
        $llm = $this->adapter('prose');
        $this->assertNull($llm->completeJson('system', 'user'));
        $this->assertSame(LlmAdapter::ERR_NOT_JSON, $llm->lastError());
    }

    public function test_chat_client_does_not_retry_a_rejected_key(): void
    {
        $calls = 0;
        $fetcher = function () use (&$calls) { $calls++; return null; };
        $chat = new AiChatLlm(new LlmAdapter('http://x/v1', 'k', 'm', $fetcher));
        $this->assertNull($chat->completePatch('Make an invoice', []));
        $this->assertSame(1, $calls);
    }
}
