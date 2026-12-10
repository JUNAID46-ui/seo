{{-- Every *html field was escaped by ContentParser before inline tags were added. --}}
@foreach($blocks as $block)
  @switch($block['type'])
    @case('paragraph')
      <p>{!! $block['html'] !!}</p>
      @break

    @case('subheading')
      <h3>{!! $block['html'] !!}</h3>
      @break

    @case('list')
      <div class="list {{ $block['ordered'] ? 'ordered' : 'bulleted' }}">
        @foreach($block['items'] as $n => $item)
          <div class="li">@if($block['ordered'])<span class="li-num">{{ $n + 1 }}</span>@else<span class="li-dot"></span>@endif{!! $item !!}</div>
        @endforeach
      </div>
      @break

    @case('quote')
      <div class="quote">
        <div class="quote-mark">&ldquo;</div>
        <p class="quote-text">{!! $block['html'] !!}</p>
        @if($block['cite'])<p class="quote-cite">{!! $block['cite'] !!}</p>@endif
      </div>
      @break

    @case('table')
      <table class="data">
        <thead><tr>
          @foreach($block['head'] as $c => $cell)
            <th class="{{ ($block['numeric'][$c] ?? false) ? 'num' : '' }}">{!! $cell !!}</th>
          @endforeach
        </tr></thead>
        <tbody>
          @foreach($block['rows'] as $r => $row)
            <tr class="{{ $r % 2 ? 'odd' : '' }}">
              @foreach($row as $c => $cell)
                <td class="{{ ($block['numeric'][$c] ?? false) ? 'num' : '' }}">{!! $cell !!}</td>
              @endforeach
            </tr>
          @endforeach
        </tbody>
      </table>
      @break

    @case('kpis')
      @php($perRow = $page['orientation'] === 'landscape' ? 4 : min(3, max(2, count($block['items']))))
      @if(count($block['items']) === 4 && $page['orientation'] !== 'landscape') @php($perRow = 2) @endif
      <table class="kpis">
        @foreach(array_chunk($block['items'], $perRow) as $chunk)
          <tr>
            @foreach($chunk as $kpi)
              <td class="kpi {{ $loop->last && count($chunk) === $perRow ? 'last' : '' }}" style="width: {{ round(100 / $perRow, 2) }}%">
                <div class="kpi-inner">
                  <div class="kpi-value">{!! $kpi['value'] !!}</div>
                  <div class="kpi-label">{!! $kpi['label'] !!}</div>
                  @if($kpi['note'] !== '')<div class="kpi-note">{!! $kpi['note'] !!}</div>@endif
                </div>
              </td>
            @endforeach
            @for($pad = count($chunk); $pad < $perRow; $pad++)<td class="kpi {{ $pad === $perRow - 1 ? 'last' : '' }}"></td>@endfor
          </tr>
        @endforeach
      </table>
      @break

    @case('chart')
      @include('pdf.partials.chart')
      @break

    @case('timeline')
      <table class="timeline">
        @foreach($block['items'] as $n => $step)
          <tr>
            <td class="tl-when">{!! $step['when'] !!}</td>
            <td class="tl-axis {{ $loop->last ? 'last' : '' }}"><div class="tl-dot"></div></td>
            <td class="tl-body">
              <div class="tl-title">{!! $step['title'] !!}</div>
              @if($step['detail'] !== '')<div class="tl-detail">{!! $step['detail'] !!}</div>@endif
            </td>
          </tr>
        @endforeach
      </table>
      @break

    @case('callout')
      <div class="callout tone-{{ $block['tone'] }}">
        @if($block['title'])<div class="callout-title">{!! $block['title'] !!}</div>@endif
        @include('pdf.partials.blocks', ['blocks' => $block['blocks']])
      </div>
      @break

    @case('group')
      @include('pdf.partials.blocks', ['blocks' => $block['blocks']])
      @break

    @case('pagebreak')
      <div class="pagebreak"></div>
      @break
  @endswitch
@endforeach
