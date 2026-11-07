from app.processing.links import parse_link, parse_links

XE_ID = "1015ce81-4d68-4e36-9b6d-ba3946b1c63c"
XE_URL = f"https://www.xe.gr/property/d/poliseis-katoikion/{XE_ID}/chalandri-agia-anna-405000-78"


def test_xe_ad_link():
    link = parse_link(XE_URL + "?utm_source=share#photos")
    assert (link.source, link.id, link.uid) == ("xe", XE_ID, f"xe:{XE_ID}")
    assert link.url == XE_URL  # tracking parameters dropped


def test_xe_link_variants():
    assert parse_link(f"xe.gr/property/d/poliseis-katoikion/{XE_ID.upper()}").id == XE_ID
    assert parse_link(f"https://m.xe.gr/property/d/enoikiaseis-katoikion/754859911/").id == "754859911"
    english = parse_link(f"https://www.xe.gr/en/property/d/property-for-sale/{XE_ID}/chalandri")
    assert english.id == XE_ID and english.url == f"https://www.xe.gr/property/d/property-for-sale/{XE_ID}/chalandri"


def test_spitogatos_ad_link():
    link = parse_link("https://www.spitogatos.gr/aggelia/1119781355?ref=share")
    assert (link.source, link.id) == ("spitogatos", "19781355")
    assert link.url == "https://www.spitogatos.gr/aggelia/1119781355"
    assert parse_link("https://en.spitogatos.gr/property/1118221142").id == "18221142"


def test_not_an_ad():
    for text in [
        "https://www.xe.gr/property/results?transaction_name=buy",  # search results, not one ad
        "https://www.spitogatos.gr/pwliseis-katoikies/chalandri",
        "https://www.example.com/aggelia/1119781355",
        "https://notxe.gr/property/d/x/754859911",
    ]:
        assert parse_link(text) is None, text


def test_parse_many_links_keeps_order_and_drops_repeats():
    text = f"""Here are the ads:
    {XE_URL}
    https://www.spitogatos.gr/aggelia/1119781355, https://www.spitogatos.gr/aggelia/1118221142;
    <{XE_URL}?again=1>
    https://www.google.com/maps
    """
    links, rejected = parse_links(text)
    assert [l.uid for l in links] == [f"xe:{XE_ID}", "spitogatos:19781355", "spitogatos:18221142"]
    assert rejected == ["https://www.google.com/maps"]  # plain words ("Here", "ads:") are not links


def test_parse_nothing():
    assert parse_links("") == ([], [])
    assert parse_links("   \n ") == ([], [])
