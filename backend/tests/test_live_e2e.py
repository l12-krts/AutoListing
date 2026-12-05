"""Live end-to-end test: real websites → real CRM → clean-up.

Opt-in only, because it creates (and then deletes) one real listing in the live CRM:

    AUTOLISTING_LIVE=1 AUTOLISTING_LIVE_CRM_USERNAME=admin AUTOLISTING_LIVE_CRM_PASSWORD=… \
        python -m pytest tests/test_live_e2e.py -s

What it checks:
1. a real spitogatos.gr search returns only private listings, normalised and matched to CRM locations;
2. one listing whose owner is not yet in the CRM is created as Ιδιωτικό-Εμπιστευτικό with its
   contact, remarks (ad date + link), the map point in Οδηγίες, public 200 m circle and photos;
3. the CRM shows exactly what was sent;
4. a newer ad of the same property is matched to it by the real matching (``DuplicateChecker``), and
   updating it (lower price, the other site's link) changes exactly that and nothing else (agents included), and its photos can be read back and compared (no photo is added twice);
5. the clean-up deletes that listing and contact and nothing else.
"""

from __future__ import annotations

import os
import time

import pytest

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("AUTOLISTING_LIVE") != "1", reason="set AUTOLISTING_LIVE=1 to run against the live sites/CRM"),
]


def test_live_pipeline_create_verify_delete():
    from app import pipeline
    from app.config import settings_store
    from app.ledger import ledger
    from app.models import SearchCriteria
    from app.processing.enrich import DuplicateChecker
    from app.processing.mapping import distance_m, entrust_remarks, map_point

    settings_store.update({
        "crm_username": os.environ["AUTOLISTING_LIVE_CRM_USERNAME"],
        "crm_password": os.environ["AUTOLISTING_LIVE_CRM_PASSWORD"],
        "chrome_path": os.environ.get("AUTOLISTING_CHROME_PATH", ""),
        "max_photos": 3,
        "dry_run": False,
    })
    crm = pipeline.make_crm(settings_store.get())
    crm.login()
    area = next(a for a in crm.search_locations(os.environ.get("AUTOLISTING_LIVE_AREA", "Μαρούσι")) if not a.get("District"))
    criteria = SearchCriteria(
        areas=[{
            "label": area["CityDescription"], "name": area["CityDescription"], "city": area["CityDescription"],
            "crm_location_id": area["ID"], "region_id": area["Region"], "county_id": area["County"], "city_id": area["City"],
        }],
        sources=["spitogatos"],
        price_min=int(os.environ.get("AUTOLISTING_LIVE_PRICE_MIN", "150000")),
        price_max=int(os.environ.get("AUTOLISTING_LIVE_PRICE_MAX", "200000")),
        max_results=8,
    )

    # 1) search
    job = pipeline.manager.start_search(criteria)
    deadline = time.time() + 900
    while job.state == "running" and time.time() < deadline:
        time.sleep(2)
    assert job.state == "review", job.error
    listings = list(job.listings.values())
    assert listings, "no private listings found; widen the live test criteria"
    for listing in listings:
        assert listing.raw["detail"].get("agent_id") in (None, 0), "a realtor listing slipped through"
        assert listing.status in ("found", "duplicate", "invalid")
    candidates = [l for l in listings if l.status == "found" and not l.crm.existing_customer_id and l.owner.phone
                  and l.location.lat is not None]
    assert candidates, "every listing found is already in the CRM; pick other live test criteria"
    target = candidates[0]

    # 2) entry (one listing only, marked as a test)
    pipeline.manager.start_submit(job, [target.uid], test_run=True)
    deadline = time.time() + 300
    while job.state == "submitting" and time.time() < deadline:
        time.sleep(1)
    assert target.status == "submitted", target.status_reason
    code, listing_id = target.crm.listing_code, target.crm.listing_id
    row = next(r for r in ledger.list() if r["crm_listing_code"] == code)
    try:
        # 3) verify in the CRM
        detail = crm.get_listing(code)
        assert int(detail["ID"]) == listing_id
        assert detail["Statusid"] == 10
        assert int(detail["Size"]) == int(round(target.size_sqm))
        assert int(detail["CurrentPrice"]) == int(target.price)
        assert detail["EntrustCust"][0]["Customerid"] == target.crm.customer_id
        # Στοιχεία Ανάθεσης → Παρατηρήσεις: the ad's creation date, then the ad link
        assert detail["EntrustCust"][0]["Comments"] == entrust_remarks(target)
        # Στοιχεία Ανάθεσης → Οδηγίες: the ad's map point
        assert detail["EntrustCust"][0]["Instructions"] == map_point(target)
        # public circle: 200 m, the ad's point inside it and within 20 m of its edge
        assert float(detail["Distance"]) == 0.2
        d = distance_m(target.location.lat, target.location.lng, float(detail["Latitude"]), float(detail["Longitude"]))
        assert 180 <= d < 200, d
        assert len(crm.listing_photos(listing_id)) == target.crm.photos_uploaded > 0

        # 4) update it like a newer ad of the same property: cheaper, and also on the other site
        photos_before = len(crm.listing_photos(listing_id))
        assert pipeline._crm_photo_hashes(crm, listing_id) is not None, "the CRM's photos cannot be compared"
        newer = target.model_copy(deep=True)
        newer.price = int(target.price) - 1000
        newer.other_urls = ["https://www.xe.gr/property/d/x/autolisting-live-test"]
        newer.status, newer.crm.existing_listing_id, newer.crm.existing_listing_code = "found", None, None
        DuplicateChecker(crm, ledger, max_photos=3).check(newer)  # the real matching finds it
        assert newer.status == "found" and newer.crm.existing_listing_code == code, newer.status_reason
        agents_before = crm.listing_agent_info(listing_id)
        pipeline.update_listing(job, crm, ledger, newer, settings_store.get(), test_run=True)
        assert newer.status == "updated", newer.status_reason
        assert not job.updates_stopped, job.warnings[-1]  # nothing but the plan changed
        after = crm.get_listing(code)
        assert int(after["CurrentPrice"]) == newer.price and after["Statusid"] == 10
        assert after["EntrustCust"][0]["Comments"] == newer.other_urls[0] + "\n" + entrust_remarks(target)  # new link on top
        assert after["EntrustCust"][0]["Customerid"] == target.crm.customer_id
        assert after["EntrustCust"][0]["Instructions"] == map_point(target)
        assert crm.listing_agent_info(listing_id) == agents_before
        assert len(crm.listing_photos(listing_id)) == photos_before  # the same photos are not added again
    finally:
        # 5) clean up, whatever happened above
        result = pipeline.delete_created([row["id"]])[0]
    assert result["ok"], result["message"]
    with pytest.raises(Exception):
        crm.get_listing(code)  # "Details for listing not found."
    assert crm.find_customers(target.owner.phone) == []
    crm.close()
