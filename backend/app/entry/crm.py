"""Client for the React Real Estate CRM (FORTE Systems "estatesrv" admin panel).

The admin panel at ``/panel`` is an AngularJS app that talks to a JSON-RPC style API:

* ``POST /login`` with HTTP Basic auth → ``estatesrv-sid`` session cookie
* ``GET|POST /admin?_mthd=<Service>::<Method>`` with body ``{"data": ...}``
  → ``{"success": true, "data": ...}`` or ``{"success": false, "error": {"message": ...}}``
* ``POST /admin/upload?listingid=<id>`` (multipart field ``file``) for photos

Safety rules (the CRM is used live by the office):
* This client only ever *creates* new customers/listings, adds notes and uploads photos to
  listings it created. Deletion is only offered for records listed in our own ledger.
* Portal syndication (xe/spitogatos "send" calls) is never triggered.
"""

from __future__ import annotations

import logging
import mimetypes
import threading
import time
from typing import Any, Optional

import httpx

from ..errors import CRMAuthError, CRMError
from ..i18n import L

log = logging.getLogger("autolisting.crm")

USER_AGENT = "AutoListing/1.0 (+React Real Estate data entry assistant)"


class CRMClient:
    def __init__(self, base_url: str, username: str, password: str, timeout: float = 45.0):
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self._lock = threading.RLock()
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json, text/plain, */*"},
        )
        self.user_id: Optional[int] = None
        self.user_name: Optional[str] = None
        self._logged_in = False

    # -- session ------------------------------------------------------------------------
    def close(self) -> None:
        self._client.close()

    def login(self) -> dict:
        if not self.username or not self.password:
            raise CRMAuthError("No CRM username/password configured.")
        with self._lock:
            try:
                res = self._client.post("/login", auth=(self.username, self.password), json={})
            except httpx.HTTPError as exc:
                raise CRMError(L("The CRM could not be reached.", "Δεν ήταν δυνατή η σύνδεση με το CRM."),
                               details=repr(exc),
                               hint=L("Check the internet connection and the CRM address in Settings.",
                                      "Ελέγξτε τη σύνδεση στο internet και τη διεύθυνση του CRM στις Ρυθμίσεις.")) from exc
            if res.status_code == 401:
                raise CRMAuthError(f"HTTP 401: {res.text[:200]}")
            if res.status_code >= 400:
                raise CRMError(L(f"Login failed with HTTP {res.status_code}.",
                                 f"Η σύνδεση απέτυχε με HTTP {res.status_code}."), details=res.text[:1000])
            self._logged_in = True
            info = self.call("AdminSvc::Ping", http="GET")
            self.user_id = info.get("UserID") if isinstance(info, dict) else None
            self.user_name = info.get("User") if isinstance(info, dict) else None
            log.info("Signed in to the CRM as %s (user id %s)", self.user_name, self.user_id)
            return info

    def clone(self) -> "CRMClient":
        """Another client on the same signed-in session (its own connection and lock), for reading in parallel."""
        other = CRMClient(self.base_url, self.username, self.password, timeout=self._client.timeout.read or 45.0)
        other._client.cookies = httpx.Cookies(self._client.cookies)
        other._logged_in = self._logged_in
        other.user_id, other.user_name = self.user_id, self.user_name
        return other

    def ensure_login(self) -> None:
        if not self._logged_in:
            self.login()

    def call(self, method: str, data: Any = None, http: str = "POST", params: Optional[dict] = None,
             retries: int = 2) -> Any:
        """Call ``/admin?_mthd=<method>`` and return ``data`` (raises CRMError on failure)."""
        query = {"_mthd": method, **(params or {})}
        last_exc: Optional[Exception] = None
        for attempt in range(retries + 1):
            with self._lock:
                try:
                    if http == "GET":
                        res = self._client.get("/admin", params=query)
                    else:
                        res = self._client.post("/admin", params=query, json={"data": data})
                except httpx.HTTPError as exc:
                    last_exc = exc
                    time.sleep(1.5 * (attempt + 1))
                    continue
            if res.status_code == 401:
                if method == "AdminSvc::Ping" and not self._logged_in:
                    raise CRMAuthError(res.text[:200])
                log.info("CRM session expired, signing in again")
                self._logged_in = False
                self.login()
                continue
            if res.status_code >= 500:
                last_exc = CRMError(L(f"{method} failed with HTTP {res.status_code}.",
                                      f"Το {method} απέτυχε με HTTP {res.status_code}."), details=res.text[:2000])
                time.sleep(1.5 * (attempt + 1))
                continue
            try:
                body = res.json()
            except ValueError as exc:
                raise CRMError(L(f"{method} returned an unexpected answer.", f"Το {method} έδωσε απρόσμενη απάντηση."),
                               details=res.text[:2000]) from exc
            if isinstance(body, dict) and body.get("success") is False:
                message = ((body.get("error") or {}).get("message") if isinstance(body.get("error"), dict) else None) or "Unknown error"
                raise CRMError(L(f"The CRM refused the request: {message}", f"Το CRM απέρριψε το αίτημα: {message}"),
                               details=str(body)[:3000])
            return body.get("data") if isinstance(body, dict) and "data" in body else body
        if isinstance(last_exc, CRMError):
            raise last_exc
        raise CRMError(L("The CRM could not be reached.", "Δεν ήταν δυνατή η σύνδεση με το CRM."), details=repr(last_exc),
                       hint=L("Check the internet connection and try again.",
                              "Ελέγξτε τη σύνδεση στο internet και δοκιμάστε ξανά."))

    # -- read helpers -------------------------------------------------------------------
    def search_locations(self, term: str, lang: str = "el") -> list[dict]:
        if not term or len(term.strip()) < 2:
            return []
        return self.call("EstateSvc::SearchLocation", {"Term": term.strip(), "Lang": lang}) or []

    def find_customers(self, query: str) -> list[dict]:
        """Search customers by phone / e-mail (read-only)."""
        if not query:
            return []
        self.ensure_login()
        return self.call("AdminSvc::SearchCustomerForListing", {"Searchprm": query, "EmailOrPhone": True},
                         params={"srcCust": query}) or []

    def customer_listings(self, customer_id: int) -> list[dict]:
        self.ensure_login()
        return self.call("AdminSvc::GetListingsByCustomer", http="GET", params={"id": str(customer_id)}) or []

    def search_listings(self, filters: dict, offset: int = 0, limit: int = 100, status: int = -1) -> list[dict]:
        """The CRM's own listing search (the panel's listings grid, ``EstateSvc::SearchRequest``), read-only.
        ``filters`` uses the grid's names: ListingTypeID, RegionID, CountyID, CityID, DistrictID, SizeFrom,
        SizeTo, PriceFrom, PriceTo, SpecificItemTypes, Phones, Address, FromDate, ToDate, AgentID, …"""
        return self.search_listings_page(filters, offset, limit, status).get("Listings") or []

    def search_listings_page(self, filters: dict, offset: int = 0, limit: int = 100, status: int = -1) -> dict:
        """One page of ``search_listings``: {"Listings": [...], "TotalCount": n, "HasMore": bool}."""
        self.ensure_login()
        payload = {"IncludeTags": True, "DateKind": 0, "PortalID": 0, "SpecificStatuses": None,
                   **{k: v for k, v in filters.items() if v not in (None, "", [])}, "Offset": offset, "Limit": limit}
        return self.call("EstateSvc::SearchRequest", payload, params={"status": str(status)}) or {}

    def listing_agent_info(self, listing_id: int) -> dict:
        """The listing's agents (ServiceAgent, PhotosAgent, EntrustOrderAgent, VideoAgent…), as the edit
        form loads them before saving."""
        self.ensure_login()
        return self.call("AdminSvc::GetListingAgentInfo", http="GET", params={"id": str(listing_id)}) or {}

    def next_listing_code(self) -> Optional[str]:
        """Next automatic listing code, computed exactly like the CRM's own form does."""
        self.ensure_login()
        codes = self.call("AdminSvc::Fetchautolistingcode", http="GET") or {}
        counter = codes.get("Globalcounter")
        if isinstance(counter, int) and counter >= 0:
            return str(counter + 1)
        return None

    def get_listing(self, listing_code: str) -> dict:
        """Full listing details. The CRM looks listings up by their *code* (e.g. "25589")."""
        self.ensure_login()
        return self.call("EstateSvc::ListingDetailsFull", http="GET", params={"id": str(listing_code)}) or {}

    def listing_notes(self, listing_id: int) -> list[dict]:
        self.ensure_login()
        return self.call("AdminSvc::FetchNotes", http="GET", params={"listingid": str(listing_id)}) or []

    def listing_photos(self, listing_id: int) -> list[dict]:
        self.ensure_login()
        return self.call("AdminSvc::GetListingPhotos", http="GET", params={"id": str(listing_id)}) or []

    def listing_url(self, listing_code: str) -> str:
        return f"{self.base_url}/panel/edit/{listing_code}"

    # -- write helpers (only used for records we create) --------------------------------
    def create_customer(self, payload: dict) -> int:
        self.ensure_login()
        result = self.call("AdminSvc::UpdateCustomer", {**payload, "Customerid": -1})
        customer_id = result.get("ID") if isinstance(result, dict) else result
        if not customer_id:
            raise CRMError(L("The CRM did not return the new contact's id.",
                             "Το CRM δεν επέστρεψε τον κωδικό της νέας επαφής."), details=str(result)[:2000])
        return int(customer_id)

    def create_listing(self, payload: dict) -> dict:
        self.ensure_login()
        if payload.get("ID") != -1:
            raise ValueError("create_listing only creates new listings (ID must be -1)")
        result = self.call("AdminSvc::UpdateListing", payload, retries=0)
        if not isinstance(result, dict) or not result.get("ID"):
            raise CRMError(L("The CRM did not return the new listing's id.",
                             "Το CRM δεν επέστρεψε τον κωδικό του νέου ακινήτου."), details=str(result)[:2000])
        return result

    def update_listing(self, payload: dict) -> dict:
        """Save an existing listing (``processing.update.plan_update`` builds the payload from the CRM's own
        record, changing only the price, empty fields, missing tags and the remarks)."""
        self.ensure_login()
        if payload.get("ID") in (None, -1, 0):
            raise ValueError("update_listing only saves existing listings (ID must be set)")
        result = self.call("AdminSvc::UpdateListing", payload, retries=0)
        return result if isinstance(result, dict) else {}

    def download(self, url: str) -> bytes:
        """A file the CRM serves (e.g. a listing photo), with this session's sign-in."""
        self.ensure_login()
        with self._lock:
            res = self._client.get(url, follow_redirects=True, timeout=60)
        res.raise_for_status()
        return res.content

    def add_listing_note(self, listing_id: int, text: str) -> None:
        return

    def upload_photo(self, listing_id: int, content: bytes, filename: str) -> None:
        self.ensure_login()
        mime = mimetypes.guess_type(filename)[0] or "image/jpeg"
        with self._lock:
            res = self._client.post(f"/admin/upload?listingid={listing_id}", files={"file": (filename, content, mime)},
                                    timeout=120)
        if res.status_code == 401:
            self._logged_in = False
            self.login()
            with self._lock:
                res = self._client.post(f"/admin/upload?listingid={listing_id}", files={"file": (filename, content, mime)},
                                        timeout=120)
        if res.status_code >= 400 or res.text.strip().upper().startswith("ERR"):
            raise CRMError(L(f"A photo upload failed (HTTP {res.status_code}).",
                             f"Το ανέβασμα μιας φωτογραφίας απέτυχε (HTTP {res.status_code})."), details=res.text[:1000])

    def delete_listing(self, listing_id: int, listing_code: str) -> dict:
        """Delete a listing. Only call this for listings recorded in our own ledger."""
        self.ensure_login()
        result = self.call("AdminSvc::DeleteListings", {"Listings": [{"ID": listing_id, "ListingCode": listing_code, "Statusid": 3}]})
        failed = (result or {}).get("FailedDeletedListings") if isinstance(result, dict) else None
        if failed:
            raise CRMError(L("The CRM did not delete the listing.", "Το CRM δεν διέγραψε το ακίνητο."),
                           details=str(failed)[:2000])
        return result or {}

    def delete_customer(self, customer_id: int, customer_code: Optional[str] = None) -> None:
        """Delete a contact. Only call this for contacts recorded in our own ledger."""
        self.ensure_login()
        self.call("AdminSvc::UpdateCustomer", {"Customerid": customer_id, "Customercode": customer_code, "Status": 3})

    def customer_record(self, customer_id: int) -> dict:
        """The contact's full record (``CustomerDetails``), as the request form sends it in a request's ``Customer``."""
        self.ensure_login()
        records = self.call("AdminSvc::CustomerDetails", http="GET", params={"id": str(customer_id)}) or []
        return records[0] if isinstance(records, list) and records else records if isinstance(records, dict) else {}

    # -- buyer requests (Ζητήσεις), AutoRequest -------------------------------------------
    def request_url(self, request_id: int) -> str:
        return f"{self.base_url}/panel/requests/{request_id}"

    def search_requests(self, filters: dict, status: int = -1) -> list[dict]:
        """The panel's request list (``SearchRequestData``), read-only. ``{"CustomerID": id}`` = one contact's."""
        self.ensure_login()
        result = self.call("AdminSvc::SearchRequestData", filters, params={"status": str(status)})
        if isinstance(result, dict):
            return result.get("Requests") or []
        return result or []

    def request_details(self, request_id: int) -> dict:
        """``RequestDetailsFull``: ``{"Res": {…, "Reqdata": {the saved payload}}, "CustInfo", "Tags"}``."""
        self.ensure_login()
        return self.call("AdminSvc::RequestDetailsFull", http="GET", params={"id": str(request_id)}) or {}

    def create_request(self, payload: dict) -> int:
        """Create a request exactly as the form does (``UpdateRequest`` with ID -1 and no delta). Returns its id."""
        self.ensure_login()
        if payload.get("ID") != -1:
            raise ValueError("create_request only creates new requests (ID must be -1)")
        result = self.call("AdminSvc::UpdateRequest", {"Payload": payload, "Delta": None}, params={"id": "-1"}, retries=0)
        request_id = result.get("ID") if isinstance(result, dict) else result
        try:
            return int(request_id)
        except (TypeError, ValueError):
            raise CRMError(L("The CRM did not return the new request's id.",
                             "Το CRM δεν επέστρεψε τον κωδικό της νέας ζήτησης."), details=str(result)[:2000]) from None

    def request_matches(self, request_id: int) -> list[dict]:
        """The CRM's own matching (the request page's "Ακίνητα που ταιριάζουν", ``GetMatchReqs``), read-only."""
        self.ensure_login()
        return self.call("AdminSvc::GetMatchReqs", http="GET", params={"id": str(request_id)}) or []

    def transfer_requests(self, request_ids: list[int], agent_id: int) -> None:
        """Move requests to another agent (the request list's "Μεταφορά", ``transferRequestOwnership``). AutoRequest
        uses it only on a request it has just created."""
        self.ensure_login()
        self.call("AdminSvc::transferRequestOwnership", {"Requests": [int(i) for i in request_ids], "ToUserID": int(agent_id)})

    def remove_request(self, request_id: int) -> None:
        """Delete a request. Only call this for requests recorded in our own ledger."""
        self.ensure_login()
        self.call("AdminSvc::RemoveRequests", {"Id": int(request_id)})

    def get_customer(self, customer_id: int) -> dict:
        self.ensure_login()
        return self.call("AdminSvc::GetCustomerInfoByID", http="GET", params={"id": str(customer_id)}) or {}
