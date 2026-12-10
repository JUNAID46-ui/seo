<div class="signoff">
  <div class="kicker">Agreement</div>
  <h2 class="signoff-title">Acceptance &amp; sign-off</h2>
  <p class="muted">By signing below, both parties confirm they have read and agree to the scope, terms and investment described in this document.</p>
  <table class="signoff-table"><tr>
    @foreach([['For '.($company_name ?: 'the provider'), $author], ['For '.($client_name ?: 'the client'), '']] as [$party, $name])
      <td>
        <div class="sig-party">{{ $party }}</div>
        <div class="sig-line"></div>
        <table class="sig-fields"><tr>
          <td><span class="inv-label">Name</span><br>{{ $name ?: ' ' }}</td>
          <td><span class="inv-label">Date</span><br>&nbsp;</td>
        </tr></table>
      </td>
    @endforeach
  </tr></table>
</div>
