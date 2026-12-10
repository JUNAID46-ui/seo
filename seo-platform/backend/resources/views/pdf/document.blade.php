<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{{ $title }}</title>
<style>
@include('pdf.partials.styles')
</style>
</head>
<body class="tpl-{{ $template }} mode-{{ $mode }} {{ $page['orientation'] }}">
<div class="sheet">
@php($needsBreak = false)

@if($include_cover)
  @if($cover)
    @include('pdf.partials.cover-art')
  @else
    @include('pdf.partials.cover')
  @endif
  @php($needsBreak = true)
@elseif(! $invoice)
  <div class="masthead">
    <table class="masthead-table"><tr>
      <td>
        @if($logo_data)<img class="masthead-logo" src="{{ $logo_data }}" alt="">@endif
        <span class="masthead-company">{{ $company_name ?: $category_label }}</span>
      </td>
      <td class="right"><span class="kicker">{{ $category_label }}</span><br><span class="muted small">{{ $document_date }}@if($reference) &nbsp;·&nbsp; {{ $reference }}@endif</span></td>
    </tr></table>
    <h1 class="masthead-title">{{ $title }}</h1>
    @if($subtitle)<p class="lede">{{ $subtitle }}</p>@endif
  </div>
@endif

@if($include_toc)
  <div class="toc {{ $needsBreak ? 'newpage' : '' }}">
    <div class="kicker">Contents</div>
    <h2 class="toc-title">What's inside</h2>
    <table class="toc-table">
      @foreach($sections as $section)
        <tr>
          <td class="toc-num">{{ $section['number'] }}</td>
          <td class="toc-name">{{ $section['heading'] }}</td>
          <td class="toc-fill"></td>
        </tr>
      @endforeach
      @if($invoice)
        <tr><td class="toc-num">{{ str_pad((string) (count($sections) + 1), 2, '0', STR_PAD_LEFT) }}</td><td class="toc-name">Invoice summary</td><td class="toc-fill"></td></tr>
      @endif
    </table>
  </div>
  @php($needsBreak = true)
@endif

@if($invoice)
  <div class="invoice {{ $needsBreak ? 'newpage' : '' }}">
    @include('pdf.partials.invoice')
  </div>
  <div class="inv-end">&nbsp;</div>
  @php($needsBreak = false)
@endif

@foreach($sections as $i => $section)
  <div class="section {{ ($needsBreak && $i === 0) ? 'newpage' : '' }}">
    @php($first = array_slice($section['blocks'], 0, 1))
    @php($rest = array_slice($section['blocks'], 1))
    {{-- Heading travels with its first block so it is never stranded at a page bottom. --}}
    @php($keep = $first && ! (($first[0]['type'] === 'table' && count($first[0]['rows']) > 14) || ($first[0]['type'] === 'timeline' && count($first[0]['items']) > 10) || ($first[0]['type'] === 'list' && count($first[0]['items']) > 14)))
    <div class="{{ $keep ? 'keep' : '' }}">
      <div class="section-head">
        <h2 class="section-title"><span class="section-num">{{ $section['number'] }}</span>{{ $section['heading'] }}</h2>
      </div>
      <div class="section-body">@include('pdf.partials.blocks', ['blocks' => $first])</div>
    </div>
    <div class="section-body">
      @include('pdf.partials.blocks', ['blocks' => $rest])
    </div>
  </div>
@endforeach

@if($include_signoff)
  @include('pdf.partials.signoff')
@endif
</div>
</body>
</html>
