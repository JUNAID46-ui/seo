"""reCAPTCHA / Turnstile widgets on real pages must not count as bot protection.

P1-03: detect_block() used to return a CAPTCHA block for any page carrying a
widget marker unless the page was over 20 KB, so a small real contact page
with reCAPTCHA failed the homepage preflight and killed the whole crawl.
A widget marker alone is not a block: only a thin challenge page (almost no
visible text) or a non-200 response is.
"""
from crawler.guard import detect_block


def _contact_page() -> str:
    """Small (~8 KB) real contact page: form + reCAPTCHA + genuine copy."""
    return (
        "<html><head><title>Contact us - Example Shop</title></head><body>"
        "<nav><a href='/'>Home</a><a href='/products'>Products</a>"
        "<a href='/about'>About</a><a href='/contact'>Contact</a></nav>"
        "<h1>Contact us</h1>"
        "<p>If you have a question about our products, delivery times or "
        "returns, our team is happy to help. Send us a message using the "
        "form below and we will get back to you within one working day.</p>"
        + "<p>Please get in touch with our team for help with your order. "
        "We aim to answer every message quickly during opening hours.</p>" * 60
        + "<form action='/contact' method='post'>"
        "<label>Your name<input name='name'></label>"
        "<label>Email address<input name='email' type='email'></label>"
        "<label>Message<textarea name='message'></textarea></label>"
        '<div class="g-recaptcha" data-sitekey="6Lc_example"></div>'
        "<button type='submit'>Send message</button></form>"
        "<footer>Example Shop Ltd, 12 High Street, Anytown. "
        "Open Monday to Friday, 9am to 5pm.</footer>"
        "</body></html>"
    )


def test_small_contact_page_with_recaptcha_is_not_a_block():
    html = _contact_page()
    assert 5000 < len(html) < 15000
    assert detect_block(200, {}, html) is None


def test_small_challenge_page_with_recaptcha_is_a_block():
    html = (
        "<html><head><title>Please verify</title></head><body>"
        '<div class="g-recaptcha" data-sitekey="6Lc_example"></div>'
        "<p>Please verify you are human to continue.</p>"
        "</body></html>"
    )
    assert detect_block(200, {}, html)["vendor"] == "CAPTCHA"


def test_large_real_page_with_recaptcha_is_not_a_block():
    html = "<html><head><title>Contact</title></head><body>" + "content " * 4000 + '<div class="g-recaptcha"></div></body></html>'
    assert detect_block(200, {}, html) is None


def test_non_200_page_with_recaptcha_is_a_block():
    assert detect_block(403, {}, _contact_page())["vendor"] == "CAPTCHA"
    assert detect_block(503, {}, _contact_page())["vendor"] == "CAPTCHA"
