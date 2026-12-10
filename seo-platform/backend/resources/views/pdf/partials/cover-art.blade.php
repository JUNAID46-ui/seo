@php
  $mt = $page['margin_top']; $ms = $page['margin_side'];
  $w = $page['width']; $h = $page['height'] - 0.6;
  $L = $cover['layout'];
  $edge = $ms + 2;
  $textLeft = $L['text_left'] !== null ? $L['text_left'] * $w : $edge;
  $textWidth = $L['text_width'] * $w;
  $metaLeft = $L['meta_left'] !== null ? $L['meta_left'] * $w : $edge;
  $metaWidth = $L['meta_width'] !== null ? $L['meta_width'] * $w : $w - 2 * $edge;
  $metaBottom = $L['meta_bottom'] ?? ($page['margin_bottom'] - 6);
  $meta = array_filter([
    'Prepared for' => $client_name,
    'Prepared by' => $author ?: $company_name,
    'Date' => $document_date,
    'Reference' => $reference ?: ($invoice['number'] ?? ''),
  ], fn ($v) => $v !== '' && $v !== null);
  $cols = max(1, min($L['meta_cols'], count($meta) ?: 1));
@endphp
<div class="cover cover-art cs-{{ $cover['family'] }} align-{{ $L['align'] }}" style="top: -{{ $mt }}mm; left: -{{ $ms }}mm; width: {{ $w }}mm; height: {{ $h }}mm; background: #FFFFFF;">
  <img class="cover-art-img" src="{{ $cover['svg'] }}" alt="" style="width: {{ $w }}mm; height: {{ $h + 0.6 }}mm;">

  @if($L['numeral'])
    <div class="cover-numeral" style="right: {{ $edge - 4 }}mm; top: {{ $h * 0.63 }}mm;">{{ $L['numeral'] }}</div>
  @endif

  @php($topLeft = $L['top_left_x'] !== null ? $L['top_left_x'] * $w : $edge)
  <table class="ca-top" style="top: {{ $mt - 4 }}mm; left: {{ $topLeft }}mm; width: {{ $w - $topLeft - $edge }}mm;"><tr>
    <td class="tone-{{ $L['top_left'] }}">
      @if($logo_data)<img class="cover-logo" src="{{ $logo_data }}" alt="">@endif
      @if($company_name)<span class="cover-company">{{ $company_name }}</span>@endif
    </td>
    <td class="right tone-{{ $L['top_right'] }}"><span class="cover-category">{{ $category_label }}</span></td>
  </tr></table>

  <div class="ca-title tone-{{ $L['title_tone'] }}" style="top: {{ $h * $L['title_top'] }}mm; left: {{ $textLeft }}mm; width: {{ $textWidth }}mm; text-align: {{ $L['align'] }};">
    <div class="cover-kicker">{{ $document_date }}</div>
    <h1 class="cover-title" style="font-size: {{ $L['title_size'] }}pt; width: 100%;">{{ $title }}</h1>
    @if($L['rule'])<div class="cover-accent-rule"></div>@else<div style="height: 6mm;"></div>@endif
    @if($subtitle)<p class="cover-subtitle" style="width: 100%;">{{ $subtitle }}</p>@endif
  </div>

  @if($meta)
    <div class="ca-meta tone-{{ $L['meta_tone'] }} {{ $L['meta_card'] ? 'ca-meta-card' : '' }}" style="left: {{ $metaLeft }}mm; width: {{ $metaWidth }}mm; bottom: {{ $metaBottom }}mm; text-align: {{ $L['align'] }};">
      <table class="cover-meta-table">
        @foreach(array_chunk($meta, $cols, true) as $row)
          <tr>
            @foreach($row as $label => $value)
              <td style="width: {{ round(100 / $cols, 2) }}%; text-align: {{ $L['align'] }};">
                <div class="cover-meta-label">{{ $label }}</div>
                <div class="cover-meta-value">{{ $value }}</div>
              </td>
            @endforeach
          </tr>
        @endforeach
      </table>
    </div>
  @endif
</div>
