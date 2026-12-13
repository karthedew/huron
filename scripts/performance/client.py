"""Exercise real HTTP sessions, including the web's OIDC redirects and signed form actions."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from time import perf_counter
from typing import TYPE_CHECKING, Any
from urllib.parse import urljoin, urlsplit

if TYPE_CHECKING:
    import httpx
    from scripts.performance.data import Case, Dataset
    from scripts.performance.stack import Stack

WEB_CASES = {
    "common",
    "label",
    "exact",
    "typo",
    "restricted-typo",
    "none",
    "type",
    "catalog-text",
    "catalog-labels",
    "catalog-state",
    "fanout",
}


class Incorrect(RuntimeError):
    """Stop immediately if a session, record, suggestion or order is wrong."""


class Incomplete(RuntimeError):
    """A successful web page reported missing catalogs."""


@dataclass(slots=True)
class Traffic:
    """Wire requests and concurrency, separate from multi-request user actions."""

    requests: int = 0
    inflight: int = 0
    peak: int = 0
    sent: int = 0
    received: int = 0
    conflicts: int = 0


class Session:
    """An independent account, cookie jar, search rotation and scratch collection."""

    def __init__(
        self,
        stack: Stack,
        dataset: Dataset,
        web: bool,
        index: int,
        name: str,
        role: str,
        http: httpx.AsyncClient,
        traffic: Traffic,
    ) -> None:
        self.http, self.traffic = http, traffic
        self.name, self.role, self.index = name, role, index
        self.web, self.dataset, self.stack = web, dataset, stack
        self.origin = stack.web if web else stack.api
        cases = dataset.cases(role)
        self._catalogs = next(case for case in cases if case.name == "type")
        self._detail = next(case for case in cases if case.name == "exact")
        self.cases = (
            tuple(
                case
                for case in cases
                if (case.name in WEB_CASES or case.name.startswith("suggest"))
            )
            if web
            else tuple(c for c in cases if c.name != "fanout")
        )
        self.cursor = index

    async def login(self) -> float:
        """Authenticate with the disposable issuer and time login separately."""
        start = perf_counter()
        if self.web:
            begin = await self.http.get(self.origin + "/auth/login")
            auth = _redirect(begin, self.stack.issuer, "/authorize")
            page = await self.http.get(auth)
            fields = _Page(page)
            chosen = await self.http.post(
                self.stack.issuer + "/authorize",
                data={"request": fields.inputs["request"], "username": self.name},
            )
            callback = _redirect(chosen, self.origin, "/auth/callback")
            result = await self.http.get(callback)
            if result.status_code != 303 or not self.http.cookies.get(
                "__Host-huron_session" if self.origin.startswith("https://") else "huron_session"
            ):
                raise Incorrect("web sign-in failed")
        else:
            token = await self.http.post(
                self.stack.issuer + "/test/id-token", json={"username": self.name}
            )
            token.raise_for_status()
            result = await self.http.post(
                self.origin + "/api/v1/auth/exchange",
                json={"company_token": token.json()["id_token"]},
            )
            result.raise_for_status()
            self.http.headers["Authorization"] = "Bearer " + result.json()["huron_token"]
        elapsed = perf_counter() - start
        await self.verify()
        return elapsed * 1000

    async def verify(self) -> None:
        """Check the actual session owner without adding a measured operation."""
        path = "/account" if self.web else "/api/v1/auth/whoami"
        result = await self.http.get(self.origin + path)
        if result.status_code != 200 or (
            self.name not in _Page(result).words
            if self.web
            else result.json()["subject"] != self.name
        ):
            raise Incorrect(f"lost or switched session for {self.name}")

    async def perform(self, operation: str, case: Case | None) -> None:
        """Run one search, browse, detail or metadata action."""
        if case:
            if self.web:
                await self._web_search(case)
            else:
                await self._api_search(case)
        elif operation == "schema":
            response = await self._request(
                "GET", "/api/v1/schemas/00000000-0000-0000-0000-00000000000b/resolved"
            )
            if response.json().get("required") != ["quality"]:
                raise Incorrect("unexpected resolved schema")
        elif operation == "publish":
            await self.publish()
        elif operation == "edit":
            before = await self.prepare(self.index + 1)
            await self.save(self.index + 1, before)
        elif operation == "browse":
            path = "/orgs/survey" if self.web else "/api/v1/catalogs?organization=survey"
            response = await self._request("GET", path)
            if self.web:
                page = _Page(response)
                # Browse tables show 20 rows. The API default includes the full fixture.
                if tuple(page.catalogs) != self._catalogs.paths[:20] or page.paths:
                    raise Incorrect("unexpected web catalog listing")
            else:
                _check(self.role, self._catalogs, response.json()["items"], None)
        else:
            identifier = self.dataset.detail.partition(".")[2]
            path = f"/catalogs/atlas/collections/{identifier}"
            response = await self._request("GET", path if self.web else "/api/v1" + path)
            if self.web:
                if self.dataset.detail not in _Page(response).identifiers:
                    raise Incorrect("wrong collection detail")
            else:
                _check(self.role, self._detail, [response.json()], None)

    async def revocation(self, admin: Session) -> dict[str, float]:
        """Warm an authorized schema, revoke the reader grant, then use the same token."""
        path = "/api/v1/catalogs/atlas/grants/reader"
        target = "/api/v1/schemas/00000000-0000-0000-0000-00000000000b/resolved"
        elapsed = {}
        for phase in ("cold", "warm"):
            start = perf_counter()
            await self.perform("schema", None)
            elapsed[phase + "_ms"] = 1000 * (perf_counter() - start)
        groups = ["perf-reader"]
        await admin._request("PUT", path, json={"ldap_groups": [], "previous_groups": groups})
        try:
            for resource in (
                target,
                "/api/v1/search?org=survey&q=ob",
                "/api/v1/search/suggestions?org=survey&q=ob",
            ):
                await self._request("GET", resource, allowed=(404,))
        finally:
            await admin._request("PUT", path, json={"ldap_groups": groups, "previous_groups": []})
        await self.perform("schema", None)
        return elapsed

    async def publish(self) -> None:
        """Race a reviewed schema version. A stale review must fail explicitly."""
        path = "/api/v1/organizations/work/schemas"
        name = "review"
        listing = await self._request("GET", path, params={"name": name, "latest": "true"})
        rows = listing.json()["items"]
        current = rows[0]["version"] if rows else 0
        result = await self._request(
            "POST",
            path,
            json={"name": name, "document": {"type": "object"}, "expected_version": current},
            allowed=(201, 412),
        )
        if result.status_code == 412:
            if result.json()["code"] != "VERSION_CONFLICT":
                raise Incorrect("unexpected publication conflict")
            self.traffic.conflicts += 1
        elif result.json()["version"] != current + 1 or result.json()["name"] != name:
            raise Incorrect("wrong published version")

    async def prepare(self, row: int) -> dict[str, str]:
        """Read the original ETag or the BFF's signed fields before an edit."""
        uid = self.dataset.edit_id(row)
        if self.web:
            response = await self._request("GET", _form(row))
            fields = _Page(response).inputs
            if fields.get("id") != uid or not fields.get("csrf") or not fields.get("tag"):
                raise Incorrect("unexpected edit target")
            return {k: fields[k] for k in ("csrf", "id", "tag")}
        response = await self._request("GET", "/api/v1/collections/" + uid)
        if response.json().get("id") != uid:
            raise Incorrect("unexpected edit target")
        return {"tag": response.headers["etag"]}

    async def save(self, row: int, before: dict[str, str]) -> int:
        """Apply a metadata patch. Only the deliberate race can return 412."""
        revision = int(before["tag"].strip('"')) + 1
        patch = {"measurement": f"{self.name}-{revision}"}
        if self.web:
            response = await self._request(
                "POST",
                _form(row).replace("?", "?/save&"),
                headers={"origin": self.origin, "accept": "text/html"},
                data={**before, "document": json.dumps(patch)},
                allowed=(303, 412) if not row else (303,),
            )
            if response.status_code == 303:
                target = _redirect(
                    response, self.origin, f"/catalogs/edits/collections/runs.row{row}/metadata"
                )
                # Follow the same redirect as a browser and check the displayed field.
                saved = _Page(await self._request("GET", target.removeprefix(self.origin)))
                if patch["measurement"] not in saved.words:
                    raise Incorrect("edit did not persist")
        else:
            response = await self._request(
                "PATCH",
                "/api/v1/collections/" + self.dataset.edit_id(row),
                headers={"If-Match": before["tag"]},
                json={"metadata": patch},
                allowed=(200, 412) if not row else (200,),
            )
            if response.status_code == 200 and (
                response.json().get("id") != self.dataset.edit_id(row)
                or response.json()["metadata"].get("measurement") != patch["measurement"]
                or response.json()["version"] != revision
            ):
                raise Incorrect("edit did not persist")
        return response.status_code

    async def _api_search(self, case: Case) -> None:
        path = "/api/v1/catalogs/atlas/search" if case.catalog else "/api/v1/search"
        if case.name.startswith("suggest"):
            path += "/suggestions"
        params = dict(case.params)
        if case.second:
            first = await self._request("GET", path, params=params)
            cursor = first.json()["next_cursor"]
            if not cursor:
                raise Incorrect("missing second page")
            _check(
                self.role,
                next(
                    c
                    for c in self.cases
                    if not c.second and c.params == case.params and c.catalog == case.catalog
                ),
                first.json()["items"],
                first.json().get("suggestion"),
            )
            params["cursor"] = cursor
        page = (await self._request("GET", path, params=params)).json()
        _check(self.role, case, page["items"], page.get("suggestion"))

    async def _web_search(self, case: Case) -> None:
        params = {k: v for k, v in case.params.items() if k not in {"org", "limit"}}
        params["organization"] = "survey"
        if case.name.startswith("suggest"):
            response = await self._request("GET", "/search/all/suggestions", params=params)
            _check(self.role, case, response.json(), None)
            return
        if case.catalog or case.name == "fanout":
            params.update(type="collection", match="exact")
            if case.catalog:
                params["catalog"] = "atlas"
        else:
            params.setdefault("type", "all")
        response = await self._request("GET", "/search", params=params)
        page = _Page(response)
        paths = page.catalogs if case.name == "type" else page.paths
        if (
            page.suggestion != case.suggestion
            or any(p not in case.paths for p in paths)
            or any(c not in self._catalogs.paths for c in page.catalogs + page.options)
            or (case.name == "type" and page.paths)
            or (case.name not in {"type", "fanout"} and page.catalogs)
        ):
            raise Incorrect(f"{self.role}/{case.name}: unexpected web record or suggestion")
        if "did not answer in time" in page.text or "Couldn't search this" in page.text:
            raise Incomplete()
        if tuple(paths) != case.paths or (
            case.name == "fanout" and tuple(page.catalogs) != self._catalogs.paths
        ):
            raise Incorrect(
                f"{self.role}/{case.name}: wrong web order or missing items, "
                f"expected {case.paths[:2]}, got {paths[:2]} ({len(paths)})"
            )

    async def _request(
        self, method: str, path: str, *, allowed: tuple[int, ...] = (200,), **kwargs: Any
    ) -> httpx.Response:
        t = self.traffic
        t.inflight += 1
        t.peak = max(t.peak, t.inflight)
        try:
            result = await self.http.request(method, self.origin + path, **kwargs)
            t.requests += 1
            t.received += result.num_bytes_downloaded
            t.sent += len(result.request.content) + len(result.request.url.raw_path)
            if result.status_code not in allowed:
                if result.status_code == 401 or result.is_redirect:
                    raise Incorrect("unexpected session change")
                result.raise_for_status()
                raise Incorrect("unexpected response status")
            return result
        finally:
            t.inflight -= 1


def _redirect(response: httpx.Response, origin: str, path: str) -> str:
    target: str = urljoin(str(response.url), response.headers.get("location", ""))
    if not response.is_redirect or target.split("?")[0] != origin + path:
        raise Incorrect(f"expected a redirect to {path}")
    return target


def _form(row: int) -> str:
    return f"/manage/metadata?catalog=edits&identifier=runs.row{row}"


def _check(role: str, case: Case, items: list[dict[str, Any]], suggestion: str | None) -> None:
    ids = tuple(item["id"] for item in items)
    paths = tuple(item.get("path", item.get("identifier", item.get("name"))) for item in items)
    if ids != case.ids or paths != case.paths or suggestion != case.suggestion:
        raise Incorrect(
            f"{role}/{case.name}: unexpected results, expected {case.paths[:2]}, "
            f"got {paths[:2]} ({len(ids)}), suggestion {suggestion!r}"
        )


class _Page(HTMLParser):
    """Read rendered links and form inputs, ignoring embedded hydration scripts."""

    def __init__(self, response: httpx.Response) -> None:
        super().__init__()
        self.paths: list[str] = []
        self.catalogs: list[str] = []
        self.options: list[str] = []
        self.identifiers: list[str] = []
        self.inputs: dict[str, str] = {}
        self.words: list[str] = []
        self.suggestion: str | None = None
        self._in_suggestion = False
        self._in_catalogs = False
        self._hidden = False
        self._url = str(response.url)
        self.feed(response.text)
        self.text = " ".join(self.words)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {k: v or "" for k, v in attrs}
        if tag == "input" and "name" in values:
            self.inputs[values["name"]] = values.get("value", "")
        if tag == "input" and "readonly" in values:
            self.identifiers.append(values.get("value", ""))
        if tag in {"script", "style"}:
            self._hidden = True
        if tag == "select":
            self._in_catalogs = values.get("name") == "catalog"
        if tag == "option" and self._in_catalogs and values.get("value"):
            self.options.append(values["value"])
        if tag == "a":
            path = urlsplit(urljoin(self._url, values.get("href", ""))).path
            match = re.fullmatch(r"/catalogs/([^/]+)/collections/([^/]+)/?", path)
            if match:
                self.paths.append(".".join(match.groups()))
            elif catalog := re.fullmatch(r"/catalogs/([^/]+)/?", path):
                self.catalogs.append(catalog[1])
            elif re.fullmatch(r"/catalogs/[^/]+/namespaces/.+|/schemas/[^/]+/?", path):
                self.paths.append(path)
            self._in_suggestion = bool(self.words and self.words[-1].endswith("Did you mean"))

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self._in_suggestion = False
        if tag == "select":
            self._in_catalogs = False
        if tag in {"script", "style"}:
            self._hidden = False

    def handle_data(self, data: str) -> None:
        if not self._hidden and (value := data.strip()):
            if self._in_suggestion:
                self.suggestion = value
            self.words.append(value)
