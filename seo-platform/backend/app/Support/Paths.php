<?php

namespace App\Support;

use Illuminate\Container\Container;
use Illuminate\Contracts\Foundation\Application;

/**
 * base_path()/storage_path() exist as soon as Composer autoloads Laravel's helpers, even when no
 * application is booted (plain PHPUnit tests, CLI scripts). Calling them then fails with
 * "Call to undefined method Container::basePath()". These wrappers use Laravel only when an
 * application is really running and fall back to paths relative to this file otherwise.
 */
final class Paths
{
    private static function app(): ?Application
    {
        $c = Container::getInstance();
        return $c instanceof Application ? $c : null;
    }

    public static function base(string $rel = ''): string
    {
        $app = self::app();
        $root = $app ? $app->basePath() : dirname(__DIR__, 2);
        return $rel === '' ? $root : $root.DIRECTORY_SEPARATOR.ltrim($rel, '/\\');
    }

    public static function storage(string $rel = ''): string
    {
        $app = self::app();
        $root = $app ? $app->storagePath() : dirname(__DIR__, 2).DIRECTORY_SEPARATOR.'storage';
        return $rel === '' ? $root : $root.DIRECTORY_SEPARATOR.ltrim($rel, '/\\');
    }
}
