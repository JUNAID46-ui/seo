@php($v = $block['view'])
<div class="chart chart-kind-{{ $v['kind'] }}">
  @if($block['title'])<div class="chart-title">{!! $block['title'] !!}</div>@endif

  @if($v['kind'] === 'canvas')
    @php($legendRows = $v['side_legend'] ?? null)
    @if($legendRows)
      <table class="pie-table"><tr>
        <td class="pie-cell" style="width: {{ $v['w'] + 8 }}mm;">
    @endif
    <div class="plot" style="height: {{ $v['h'] }}mm; width: {{ $v['w'] }}mm;">
      <img class="plot-img" src="{{ $v['svg'] }}" alt="" style="left: 0; width: {{ $v['w'] }}mm; height: {{ $v['h'] }}mm;">
      @foreach($v['labels'] as $l)
        <div class="cl {{ $l['c'] }}" style="left: {{ $l['x'] }}mm; top: {{ $l['y'] }}mm; width: {{ $l['w'] }}mm; text-align: {{ $l['a'] }};">{!! $l['t'] !!}</div>
      @endforeach
    </div>
    @if($legendRows)
        </td>
        <td class="legend-cell">
          <table class="legend-table">
            @foreach($legendRows as $item)
              <tr>
                <td class="legend-swatch"><span style="background: {{ $item['color'] }};"></span></td>
                <td class="legend-label">{!! $item['label'] !!}</td>
                <td class="legend-value">{!! $item['display'] !!}</td>
                <td class="legend-pct">{{ $item['percent'] }}</td>
              </tr>
            @endforeach
          </table>
        </td>
      </tr></table>
    @endif
    @if(! empty($v['table']))
      <table class="legend-table map-table">
        @foreach(array_chunk($v['table'], 2) as $pair)
          <tr>
            @foreach($pair as $item)
              <td class="legend-label">{!! $item['label'] !!}</td><td class="legend-value">{!! $item['display'] !!}</td>
            @endforeach
          </tr>
        @endforeach
      </table>
    @endif
    @php($v['legend'] = $v['legend_override'] ?? [])

  @elseif($v['kind'] === 'heatmap')
    <table class="data heatmap">
      @if($v['head'])
        <thead><tr><th></th>@foreach($v['head'] as $hcell)<th class="num">{!! $hcell !!}</th>@endforeach</tr></thead>
      @endif
      <tbody>
        @foreach($v['rows'] as $row)
          <tr><td class="hm-label">{!! $row['label'] !!}</td>
            @foreach($row['cells'] as $cell)<td class="num hm-cell" style="background: {{ $cell['bg'] }}; color: {{ $cell['fg'] }};">{!! $cell['text'] !!}</td>@endforeach
          </tr>
        @endforeach
      </tbody>
    </table>
    <div class="hm-scale"><span class="muted">{!! $v['low'] !!}</span>
      <span class="hm-swatch" style="background: {{ $v['scale'][0] }};"></span><span class="hm-swatch" style="background: {{ $v['scale'][1] }};"></span>
      <span class="muted">{!! $v['high'] !!}</span></div>

  @elseif($v['kind'] === 'bar')
    <table class="chart-table">
      @foreach($v['rows'] as $row)
        @foreach($row['bars'] as $b => $bar)
          <tr class="{{ $b === count($row['bars']) - 1 ? 'chart-row-end' : '' }}">
            <td class="chart-label">@if($b === 0){!! $row['label'] !!}@endif</td>
            <td class="chart-track"><div class="chart-rail" style="height: {{ count($row['bars']) > 1 ? 2.6 : 4.2 }}mm"><div class="chart-bar" style="width: {{ max(1.5, $bar['percent']) }}%; height: {{ count($row['bars']) > 1 ? 2.6 : 4.2 }}mm; background: {{ $bar['color'] }};"></div></div></td>
            <td class="chart-value">{!! $bar['display'] !!}</td>
          </tr>
        @endforeach
      @endforeach
    </table>

  @elseif($v['kind'] === 'progress')
    @foreach($v['items'] as $item)
      <div class="progress-item">
        <table class="progress-head"><tr>
          <td class="progress-label">{!! $item['label'] !!}</td>
          <td class="progress-value">{!! $item['display'] !!}@if($item['target']) <span class="muted">/ {!! $item['target'] !!}</span>@endif</td>
        </tr></table>
        <div class="progress-rail"><div class="progress-bar" style="width: {{ max(1, $item['percent']) }}%; background: {{ $item['color'] }};"></div></div>
      </div>
    @endforeach

  @elseif($v['kind'] === 'gauge')
    <table class="gauge-table"><tr>
      @foreach($v['items'] as $g)
        <td style="width: {{ round(100 / count($v['items']), 2) }}%">
          <div class="gauge-box" style="width: {{ $g['w'] }}mm;">
            <img src="{{ $g['svg'] }}" alt="" style="width: {{ $g['w'] }}mm; height: {{ $g['h'] }}mm;">
            <div class="gauge-value">{!! $g['display'] !!}</div>
          </div>
          <div class="gauge-label">{!! $g['label'] !!}</div>
        </td>
      @endforeach
    </tr></table>

  @elseif($v['kind'] === 'pie')
    <table class="pie-table"><tr>
      <td class="pie-cell" style="width: {{ $v['size'] + 8 }}mm;">
        <img src="{{ $v['svg'] }}" alt="" style="width: {{ $v['size'] }}mm; height: {{ $v['size'] }}mm; display: block;">
        @if($v['donut'])
          {{-- Negative margins pull the label into the hole without relative positioning. --}}
          <div class="donut-center" style="width: {{ $v['size'] }}mm; margin-top: -{{ $v['size'] / 2 + 6.5 }}mm; height: 13mm; margin-bottom: {{ $v['size'] / 2 - 6.5 }}mm;">
            <div class="donut-total">{!! $v['center'] !!}</div>
            <div class="donut-caption">{!! $v['center_caption'] !!}</div>
          </div>
        @endif
      </td>
      <td class="legend-cell">
        <table class="legend-table">
          @foreach($v['legend'] as $item)
            <tr>
              <td class="legend-swatch"><span style="background: {{ $item['color'] }};"></span></td>
              <td class="legend-label">{!! $item['label'] !!}</td>
              @if($v['show_values'])<td class="legend-value">{!! $item['display'] !!}</td>@endif
              <td class="legend-pct">{{ $item['percent'] }}</td>
            </tr>
          @endforeach
        </table>
      </td>
    </tr></table>

  @else
    <div class="plot" style="height: {{ $v['plot_h'] }}mm;">
      @foreach($v['ticks'] as $tick)
        <div class="plot-tick" style="top: {{ $tick['top'] }}mm; width: {{ $v['axis'] - 2 }}mm;">{!! $tick['label'] !!}</div>
      @endforeach
      <img class="plot-img" src="{{ $v['svg'] }}" alt="" style="left: {{ $v['axis'] }}mm; width: {{ $v['plot_w'] }}mm; height: {{ $v['plot_h'] }}mm;">
      @foreach($v['values'] as $label)
        <div class="plot-value" style="left: {{ $label['left'] }}mm; width: {{ $label['width'] }}mm; top: {{ $label['top'] }}mm;">{!! $label['text'] !!}</div>
      @endforeach
    </div>
    <table class="plot-cats {{ $v['dense'] ? 'dense' : '' }}" style="margin-left: {{ $v['axis'] }}mm; width: {{ $v['plot_w'] }}mm;"><tr>
      @foreach($v['categories'] as $cat)
        <td style="width: {{ round(100 / max(1, count($v['categories'])), 3) }}%">{!! $cat !!}</td>
      @endforeach
    </tr></table>
  @endif

  @if(! empty($v['legend']) && $v['kind'] !== 'pie')
    <div class="chart-legend">
      @foreach($v['legend'] as $item)
        <span class="legend-item"><span class="legend-dot" style="background: {{ $item['color'] }};"></span>{!! $item['label'] !!}</span>
      @endforeach
    </div>
  @endif
</div>
