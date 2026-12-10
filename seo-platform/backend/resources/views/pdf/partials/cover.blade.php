@php
  $mt = $page['margin_top']; $ms = $page['margin_side'];
  $w = $page['width']; $h = $page['height'] - 0.6;
  $meta = array_filter([
    'Prepared for' => $client_name,
    'Prepared by' => $author ?: $company_name,
    'Date' => $document_date,
    'Reference' => $reference ?: ($invoice['number'] ?? ''),
  ], fn ($v) => $v !== '' && $v !== null);
@endphp
<div class="cover cover-{{ $template }}" style="top: -{{ $mt }}mm; left: -{{ $ms }}mm; width: {{ $w }}mm; height: {{ $h }}mm;">

  {{-- Template decorations (absolutely positioned, drawn first) --}}
  @if($template === 'northstar')
    <div class="deco-band" style="height: {{ $h }}mm;"></div>
  @elseif($template === 'signal')
    <div class="deco-orb" style="width: {{ $w * 0.9 }}mm; height: {{ $w * 0.9 }}mm; right: -{{ $w * 0.35 }}mm; top: -{{ $w * 0.3 }}mm;"></div>
  @elseif($template === 'canvas')
    <div class="deco-circle-a" style="width: {{ $w * 0.7 }}mm; height: {{ $w * 0.7 }}mm; right: -{{ $w * 0.24 }}mm; top: -{{ $w * 0.22 }}mm;"></div>
    <div class="deco-circle-b" style="width: {{ $w * 0.2 }}mm; height: {{ $w * 0.2 }}mm; right: {{ $w * 0.2 }}mm; top: {{ $h * 0.58 }}mm;"></div>
  @elseif($template === 'gridline')
    <table class="deco-grid" style="width: {{ $w }}mm; height: {{ $h }}mm;">
      @for($r = 0; $r < (int) floor($h / 18); $r++)
        <tr>@for($c = 0; $c < (int) floor($w / 18); $c++)<td style="height: 18mm; width: 18mm;">&nbsp;</td>@endfor</tr>
      @endfor
    </table>
  @endif

  <div class="cover-inner" style="padding: {{ $mt - 4 }}mm {{ $ms + 2 }}mm 0 {{ $template === 'northstar' ? $ms + 12 : $ms + 2 }}mm;">
    <table class="cover-top"><tr>
      <td>
        @if($logo_data)<img class="cover-logo" src="{{ $logo_data }}" alt="">@endif
        @if($company_name)<span class="cover-company">{{ $company_name }}</span>@endif
      </td>
      <td class="right"><span class="cover-category">{{ $category_label }}</span></td>
    </tr></table>

    <div class="cover-title-block" style="margin-top: {{ $template === 'monograph' ? $h * 0.32 : ($page['orientation'] === 'landscape' ? $h * 0.16 : $h * 0.22) }}mm;">
      <div class="cover-kicker">{{ $document_date }}</div>
      <h1 class="cover-title">{{ $title }}</h1>
      @if($template !== 'monograph')<div class="cover-accent-rule"></div>@endif
      @if($subtitle)<p class="cover-subtitle">{{ $subtitle }}</p>@endif
    </div>
  </div>

  @if($meta)
    <div class="cover-meta" style="left: {{ $template === 'northstar' ? $ms + 12 : $ms + 2 }}mm; right: {{ $ms + 2 }}mm; bottom: {{ $page['margin_bottom'] - 6 }}mm;">
      <table class="cover-meta-table"><tr>
        @foreach($meta as $label => $value)
          <td style="width: {{ round(100 / count($meta), 2) }}%">
            <div class="cover-meta-label">{{ $label }}</div>
            <div class="cover-meta-value">{{ $value }}</div>
          </td>
        @endforeach
      </tr></table>
    </div>
  @endif
</div>
