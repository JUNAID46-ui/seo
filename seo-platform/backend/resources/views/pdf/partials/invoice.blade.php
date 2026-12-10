<table class="inv-head"><tr>
  <td>
    @if(! $include_cover && ($logo_data || $company_name))
      <div class="inv-brand">
        @if($logo_data)<img class="masthead-logo" src="{{ $logo_data }}" alt="">@endif
        <span class="masthead-company">{{ $company_name }}</span>
      </div>
    @endif
    <div class="kicker">{{ $category_label }}</div>
    <h2 class="inv-title">{{ $invoice['number'] ? 'No. '.$invoice['number'] : $title }}</h2>
  </td>
  <td class="right">
    @if($status === 'paid')<span class="stamp stamp-paid">Paid</span>@endif
    <div class="inv-due-label">Balance due</div>
    <div class="inv-due">{{ $invoice['balance_due'] }}</div>
    <div class="muted small">{{ $invoice['currency'] }}</div>
  </td>
</tr></table>

<table class="inv-parties"><tr>
  <td>
    <div class="inv-label">From</div>
    <div class="inv-party">{{ $company_name ?: 'Your company' }}</div>
    @if($company_details)<div class="inv-address">{!! nl2br(e($company_details)) !!}</div>@endif
  </td>
  <td>
    <div class="inv-label">Bill to</div>
    <div class="inv-party">{{ $client_name ?: 'Client name' }}</div>
    @if($client_details)<div class="inv-address">{!! nl2br(e($client_details)) !!}</div>@endif
  </td>
  <td class="inv-dates">
    <div class="inv-date-row"><span class="inv-label">Issued</span><span class="inv-date-val">{{ $document_date }}</span></div>
    @if($invoice['due_date'])<div class="inv-date-row"><span class="inv-label">Due</span><span class="inv-date-val">{{ $invoice['due_date'] }}</span></div>@endif
    @if($reference)<div class="inv-date-row"><span class="inv-label">Reference</span><span class="inv-date-val">{{ $reference }}</span></div>@endif
  </td>
</tr></table>

<table class="data inv-items">
  <thead><tr>
    <th style="width: 52%">Description</th>
    <th class="num" style="width: 12%">Qty</th>
    <th class="num" style="width: 18%">Unit price</th>
    <th class="num" style="width: 18%">Amount</th>
  </tr></thead>
  <tbody>
    @foreach($invoice['lines'] as $r => $line)
      <tr class="{{ $r % 2 ? 'odd' : '' }}">
        <td>
          <div class="inv-item">{{ $line['description'] }}</div>
          @if($line['details'])<div class="inv-item-details">{{ $line['details'] }}</div>@endif
        </td>
        <td class="num">{{ $line['quantity'] }}</td>
        <td class="num">{{ $line['unit_price'] }}</td>
        <td class="num strong">{{ $line['amount'] }}</td>
      </tr>
    @endforeach
  </tbody>
</table>

@php
  $rows = [['Subtotal', $invoice['subtotal'], '']];
  if ($invoice['discount']) { $rows[] = ['Discount', '−'.$invoice['discount'], '']; }
  if ($invoice['tax']) { $rows[] = [$invoice['tax_label'].' ('.$invoice['tax_rate'].'%)', $invoice['tax'], '']; }
  $rows[] = ['Total', $invoice['total'], 'inv-total'];
  if ($invoice['paid']) { $rows[] = ['Amount paid', '−'.$invoice['paid'], '']; }
  $rows[] = ['Balance due', $invoice['balance_due'], 'inv-balance'];
@endphp
<div class="inv-summary">
  <div class="inv-side">
    @if($invoice['payment_details'])
      <div class="inv-label">Payment details</div>
      <div class="inv-notes">{!! nl2br(e($invoice['payment_details'])) !!}</div>
    @endif
    @if($invoice['notes'])
      <div class="inv-label" style="margin-top: {{ $invoice['payment_details'] ? '4mm' : '0' }}">Notes</div>
      <div class="inv-notes">{!! nl2br(e($invoice['notes'])) !!}</div>
    @endif
  </div>
  <table class="inv-totals">
    @foreach($rows as [$label, $amount, $class])
      <tr class="{{ $class }}"><td>{{ $label }}</td><td class="num">{{ $amount }}</td></tr>
    @endforeach
  </table>
  <div class="clear"></div>
</div>
