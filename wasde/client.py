"""Download and parse WASDE XML reports from USDA ESMIS archive."""
import logging
import re
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests
from lxml import etree

log = logging.getLogger(__name__)

RAW_DIR = Path(__file__).parent / "data" / "raw"

# ESMIS archive (primary — 4+ years of XML reports)
ESMIS_BASE = "https://esmis.nal.usda.gov"
ESMIS_PUB = "/publication/world-agricultural-supply-and-demand-estimates"

# Cornell (fallback for most recent reports)
CORNELL_BASE = "https://usda.library.cornell.edu"
CORNELL_PUB = "/concern/publications/3t945q76s"

# Sub-report tags → commodity keys
SR_MAP: dict[str, str] = {
    # US sheets
    "sr11": "US_Wheat",
    "sr12": "US_Corn",
    "sr13": "US_Sorghum_Barley_Oats",
    "sr14": "US_Rice",
    "sr15": "US_Soybeans",
    "sr16": "US_Sugar",
    "sr17": "US_Cotton",
    # World sheets (sr + cont'd pairs)
    "sr18": "World_Wheat",
    "sr19": "World_Wheat",  # Cont'd (projections)
    "sr20": "World_Coarse_Grain",
    "sr21": "World_Coarse_Grain",
    "sr22": "World_Corn",
    "sr23": "World_Corn",
    "sr24": "World_Rice",
    "sr25": "World_Rice",
    "sr26": "World_Cotton",
    "sr27": "World_Cotton",
    "sr28": "World_Soybeans",
}

# Which SR tags are world sheets (use region-based parsing)
WORLD_SR_TAGS = {
    "sr18", "sr19", "sr20", "sr21", "sr22", "sr23",
    "sr24", "sr25", "sr26", "sr27", "sr28",
}

# Normalize month names to 3-letter abbreviations
MONTH_NORM: dict[str, str] = {
    "January": "Jan", "February": "Feb", "March": "Mar",
    "April": "Apr", "May": "May", "June": "Jun",
    "July": "Jul", "August": "Aug", "September": "Sep",
    "October": "Oct", "November": "Nov", "December": "Dec",
    "Jan": "Jan", "Feb": "Feb", "Mar": "Mar", "Apr": "Apr",
    "Jun": "Jun", "Jul": "Jul", "Aug": "Aug", "Sep": "Sep",
    "Oct": "Oct", "Nov": "Nov", "Dec": "Dec",
}


# ── Discovery ────────────────────────────────────────────────────────


def _parse_release_datetime(raw: str | None) -> datetime | None:
    """Parse ESMIS release_datetime like '2026-04-09T12:00:00+0000'."""
    if not raw:
        return None
    try:
        # Strip timezone suffix for parsing
        clean = re.sub(r'[+-]\d{4}$', '', raw)
        return datetime.strptime(clean, "%Y-%m-%dT%H:%M:%S")
    except (ValueError, TypeError):
        return None


def get_available_reports() -> list[dict]:
    """Discover all WASDE XML reports via ESMIS API + local files.

    Returns list of {date, xml_url, filename} sorted by date ascending.
    """
    reports: dict[str, dict] = {}  # mmyy → report dict

    # 1. ESMIS REST API (pub ID 1659 = WASDE, 697 releases)
    _discover_via_api(reports)

    # 2. Always scrape ESMIS HTML pages to fill API gaps
    # (API misses Nov 2018–Jul 2021 where files are named "latest.xml")
    api_count = len(reports)
    _scrape_esmis_html(reports)
    html_new = len(reports) - api_count
    if html_new:
        log.info(f"HTML scrape found {html_new} reports missing from API")

    # 3. Scrape Cornell (recent reports as backup)
    _scrape_cornell(reports)

    # 4. Pick up locally downloaded XML files
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    for f in RAW_DIR.glob("wasde*.xml"):
        mmyy = f.stem.replace("wasde", "")
        if len(mmyy) == 4 and mmyy not in reports:
            reports[mmyy] = _build_report(mmyy, f"file://{f}")

    result = sorted(reports.values(), key=lambda x: x["date"])
    log.info(f"Found {len(result)} WASDE reports total")
    return result


def _discover_via_api(reports: dict[str, dict]) -> None:
    """Use ESMIS REST API to discover all WASDE releases with XML files.

    API: GET /api/v1/release/findByPubId/1659?page=N
    Publication 1659 = World Agricultural Supply and Demand Estimates

    File naming patterns:
      - New: wasde0426.xml  (MMYY)
      - Old: wasde-04-10-2026.xml  (MM-DD-YYYY)
    """
    api_base = f"{ESMIS_BASE}/api/v1"
    # Match both naming patterns
    pat_new = re.compile(r'wasde(\d{4})\.xml')
    pat_old = re.compile(r'wasde-(\d{2})-\d{2}-(\d{4})\.xml')

    for page in range(30):  # 25 per page × 30 = 750 releases max
        try:
            r = requests.get(
                f"{api_base}/release/findByPubId/1659",
                params={"page": page},
                timeout=15,
            )
            r.raise_for_status()
            data = r.json()
        except Exception:
            log.warning(f"ESMIS API page {page} failed, stopping")
            break

        results = data.get("results", [])
        if not results:
            break

        for release in results:
            files = release.get("files", [])
            if not isinstance(files, list):
                continue
            for file_info in files:
                file_str = str(file_info)
                if ".xml" not in file_str:
                    continue

                # Extract MMYY from either pattern
                mmyy = None
                m_new = pat_new.search(file_str)
                m_old = pat_old.search(file_str)

                if m_new:
                    mmyy = m_new.group(1)
                elif m_old:
                    month, year = m_old.group(1), m_old.group(2)
                    mmyy = f"{month}{year[2:]}"

                if mmyy and mmyy not in reports:
                    url = file_str if file_str.startswith("http") else f"{ESMIS_BASE}{file_str}"
                    pub_date = _parse_release_datetime(
                        release.get("release_datetime")
                    )
                    reports[mmyy] = _build_report(mmyy, url, pub_date)

        # Also capture TXT files when XML not available
        pat_txt_new = re.compile(r'wasde(\d{4})\.txt')
        pat_txt_old = re.compile(r'wasde-(\d{2})-\d{2}-(\d{4})\.txt')

        for release in results:
            files = release.get("files", [])
            if not isinstance(files, list):
                continue
            for file_info in files:
                file_str = str(file_info)
                if ".txt" not in file_str:
                    continue

                mmyy = None
                m = pat_txt_new.search(file_str)
                m2 = pat_txt_old.search(file_str)
                if m:
                    mmyy = m.group(1)
                elif m2:
                    month, year = m2.group(1), m2.group(2)
                    mmyy = f"{month}{year[2:]}"

                if mmyy and mmyy not in reports:
                    url = file_str if file_str.startswith("http") else f"{ESMIS_BASE}{file_str}"
                    pub_date = _parse_release_datetime(
                        release.get("release_datetime")
                    )
                    reports[mmyy] = _build_report(mmyy, url, pub_date)

        total_pages = data.get("pager", {}).get("total_pages", 0)
        if page + 1 >= total_pages:
            break

    log.info(f"ESMIS API: {len(reports)} reports discovered (XML + TXT)")


def _scrape_esmis_html(reports: dict[str, dict]) -> None:
    """Scrape ESMIS HTML pages for XML download links.

    Handles three filename patterns on the ESMIS archive:
      - wasde{MMYY}.xml        (Aug 2021+)
      - latest.xml             (Nov 2018 – Jul 2021, date from <time> tag)
      - wasde-MM-DD-YYYY.xml   (pre-Nov 2018)
      - WASDE-NNN-Month-DD-YYYY.xml  (occasional variant)

    HTML structure per download link:
      <a href="...xml"><span><time datetime="YYYY-MM-DD...">
      Mon DD YYYY</time> - </span>xml</a>
    """
    # Match XML href + embedded <time datetime="..."> in same <a> tag
    # HTML: <a href="...xml" class="..."><span class="...">
    #        <time datetime="YYYY-MM-DDT...">...</time>...</span>xml</a>
    xml_with_time = re.compile(
        r'<a\s+href="(/sites/default/release-files/[^"]+\.xml)"[^>]*>'
        r'[^<]*<[^>]*>[^<]*<time\s+datetime="(\d{4})-(\d{2})-(\d{2})',
        re.IGNORECASE,
    )
    # Filename-based MMYY extraction
    pat_new = re.compile(r'wasde(\d{4})\.xml$')
    pat_old = re.compile(r'wasde-(\d{2})-(\d{2})-(\d{4})\.xml$')

    consecutive_empty = 0
    for page in range(40):  # ~10 per page × 40 = 400 releases max
        url = f"{ESMIS_BASE}{ESMIS_PUB}?page={page}"
        try:
            r = requests.get(url, timeout=15)
            r.raise_for_status()
        except Exception:
            break

        matches = xml_with_time.findall(r.text)
        if not matches:
            consecutive_empty += 1
            if consecutive_empty >= 2:
                break
            continue
        consecutive_empty = 0

        new_count = 0
        for full_path, dt_year, dt_month, dt_day in matches:
            filename = full_path.rsplit("/", 1)[-1]
            mmyy = None
            pub_date = None

            # Extract pub_date from <time datetime="YYYY-MM-DD">
            try:
                pub_date = datetime(
                    int(dt_year), int(dt_month), int(dt_day),
                )
            except ValueError:
                pass

            # Strategy 1: wasde{MMYY}.xml
            m = pat_new.search(filename)
            if m:
                mmyy = m.group(1)

            # Strategy 2: wasde-MM-DD-YYYY.xml
            if not mmyy:
                m = pat_old.search(filename)
                if m:
                    mmyy = f"{m.group(1)}{m.group(3)[2:]}"

            # Strategy 3: any unresolved filename (latest.xml, WASDE-NNN-*,
            # etc.) — derive MMYY from <time datetime="..."> tag
            if not mmyy and pub_date is not None:
                mmyy = f"{pub_date.month:02d}{pub_date.year % 100:02d}"

            if mmyy and mmyy not in reports:
                xml_url = (
                    full_path if full_path.startswith("http")
                    else f"{ESMIS_BASE}{full_path}"
                )
                reports[mmyy] = _build_report(mmyy, xml_url, pub_date)
                new_count += 1

        log.debug(
            f"ESMIS HTML page {page}: +{new_count} new, "
            f"{len(reports)} total"
        )

    log.info(f"ESMIS HTML: {len(reports)} reports after scrape")


def _scrape_cornell(reports: dict[str, dict]) -> None:
    """Scrape Cornell for XML download links (recent reports)."""
    url = f"{CORNELL_BASE}{CORNELL_PUB}"
    try:
        r = requests.get(url, timeout=30)
        r.raise_for_status()
    except Exception:
        log.warning("Cornell scrape failed")
        return

    for rid, fname in re.findall(
        r'/sites/default/release-files/(\d+)/(wasde\d{4})\.xml', r.text,
    ):
        mmyy = fname.replace("wasde", "")
        if mmyy not in reports:
            reports[mmyy] = _build_report(
                mmyy,
                f"{CORNELL_BASE}/sites/default/release-files/{rid}/{fname}.xml",
            )

    for full_path, fname in re.findall(
        r'(/sites/default/release-files/3t945q76s/\w+/\w+/(wasde\d{4})\.xml)',
        r.text,
    ):
        mmyy = fname.replace("wasde", "")
        if mmyy not in reports:
            reports[mmyy] = _build_report(
                mmyy, f"{CORNELL_BASE}{full_path}",
            )


def _build_report(
    mmyy: str,
    url: str,
    pub_date: datetime | None = None,
) -> dict:
    """Build report dict from MMYY code and download URL."""
    month = int(mmyy[:2])
    yy = int(mmyy[2:])
    year = 1900 + yy if yy > 50 else 2000 + yy  # 95→1995, 26→2026
    ext = "txt" if ".txt" in url else "xml"

    # Try to extract pub_date from old-style filename if not from API
    if pub_date is None:
        m = re.search(r'wasde-(\d{2})-(\d{2})-(\d{4})', url)
        if m:
            try:
                pub_date = datetime(
                    int(m.group(3)), int(m.group(1)), int(m.group(2)),
                )
            except ValueError:
                pass

    return {
        "date": datetime(year, month, 1),
        "xml_url": url,  # key kept as xml_url for backward compat
        "filename": f"wasde{mmyy}.{ext}",
        "pub_date": pub_date,
    }


# ── Download ─────────────────────────────────────────────────────────


def download_report(
    xml_url: str,
    filename: str,
    force: bool = False,
) -> Path:
    """Download a WASDE XML report to wasde/data/raw/.

    Returns path to file. Skips if already exists (unless force=True).
    """
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    filepath = RAW_DIR / filename

    if filepath.exists() and not force:
        log.debug(f"Already downloaded: {filename}")
        return filepath

    if xml_url.startswith("file://"):
        return filepath

    # Retry with backoff (USDA DNS can be flaky)
    import time
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            r = requests.get(xml_url, timeout=60)
            r.raise_for_status()
            filepath.write_bytes(r.content)
            log.info(f"Downloaded: {filename} ({len(r.content):,} bytes)")
            return filepath
        except (requests.ConnectionError, requests.Timeout) as exc:
            last_err = exc
            if attempt < 3:
                wait = 2 ** attempt
                log.warning(f"Retry {attempt + 1}/3 for {filename} in {wait}s")
                time.sleep(wait)
    raise last_err  # type: ignore[misc]


# ── XML Parsing ──────────────────────────────────────────────────────


def parse_report(filepath: Path) -> dict[str, pd.DataFrame]:
    """Parse WASDE report (XML or TXT) into structured DataFrames.

    Returns dict keyed by commodity (e.g. "US_Corn").
    Each DataFrame: columns=[attribute, year1, year2, ...].
    """
    if filepath.suffix == ".txt":
        return parse_txt_report(filepath)

    xml_bytes = filepath.read_bytes()
    root = etree.fromstring(xml_bytes)

    result: dict[str, pd.DataFrame] = {}
    for sr_tag, commodity_key in SR_MAP.items():
        report_elem = root.find(f".//{sr_tag}/Report")
        if report_elem is None:
            report_elem = root.find(f".//{sr_tag}")
        if report_elem is None:
            continue

        try:
            if sr_tag in WORLD_SR_TAGS:
                df = _parse_world_xml_subreport(report_elem)
            else:
                df = _parse_xml_subreport(report_elem)

            if df is not None and not df.empty:
                if commodity_key in result:
                    # Merge Cont'd pages (e.g. sr18 + sr19 = World_Wheat)
                    result[commodity_key] = pd.concat(
                        [result[commodity_key], df], ignore_index=True,
                    )
                else:
                    result[commodity_key] = df
        except Exception:
            log.exception(f"Failed to parse {sr_tag} ({commodity_key})")

    log.info(f"Parsed {filepath.name}: {len(result)} commodities")
    return result


def _parse_xml_subreport(report_elem) -> pd.DataFrame | None:
    """Extract attribute/year/value triples from a US sub-report XML."""
    rows = []

    for elem in report_elem.iter():
        # Find Cell elements with cell_value attributes
        cell_val = None
        for akey, aval in elem.attrib.items():
            if akey.startswith("cell_value"):
                cell_val = aval.replace(",", "").strip()
                break
        if cell_val is None:
            continue

        try:
            value = float(cell_val)
        except ValueError:
            continue

        # Walk ancestors to find attribute, market_year, forecast_month
        attr_name = _find_ancestor_attr(elem, "attribute")
        market_year = _find_ancestor_attr(elem, "market_year")
        forecast_month = _find_ancestor_attr(elem, "forecast_month")

        if not attr_name or not market_year:
            continue

        # Clean year: "2024/25 Est." → "2024/25"
        year = (
            market_year
            .replace(" Est.", "").replace(" Proj.", "")
            .split("(")[0].strip()
        )

        # Normalize month
        month = MONTH_NORM.get(forecast_month, "") if forecast_month else ""
        col = f"{year} {month}".strip() if month else year

        rows.append({
            "attribute": attr_name.strip(),
            "column": col,
            "value": value,
        })

    if not rows:
        return None

    df = pd.DataFrame(rows)
    # Pivot: one row per attribute, one column per year/month
    pivoted = df.pivot_table(
        index="attribute", columns="column",
        values="value", aggfunc="first",
    ).reset_index()
    return pivoted


def _parse_world_xml_subreport(report_elem) -> pd.DataFrame | None:
    """Extract attribute/country/year/value from a World sub-report XML.

    World sheets use region1/region2 for countries, region_header for years,
    attribute1/attribute2 for supply/demand categories.
    """
    rows = []

    for elem in report_elem.iter():
        cell_val = None
        for k, v in elem.attrib.items():
            if "cell_value" in k:
                cell_val = v.replace(",", "").strip()
                break
        if cell_val is None:
            continue
        try:
            value = float(cell_val)
        except ValueError:
            continue

        attribute = None
        country = None
        year = None
        month = None

        parent = elem.getparent()
        depth = 0
        while parent is not None and depth < 15:
            for k, v in parent.attrib.items():
                if k.startswith("attribute") and attribute is None:
                    attribute = v.strip().replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
                elif k.startswith("region") and "header" not in k and country is None:
                    # Clean footnote markers: "World  3/" → "World"
                    country = re.sub(r"\s+\d+/", "", v.strip())
                elif k.startswith("region_header") and year is None:
                    year = v.strip()
                elif k.startswith("forecast_month") and month is None:
                    month = v.strip()
            parent = parent.getparent()
            depth += 1

        if attribute and country and year:
            yr = re.sub(r"\s*(Est\.|Proj\.)", "", year).strip()
            yr_match = re.search(r"(\d{4}/\d{2})", yr)
            if yr_match:
                yr = yr_match.group(1)
            m = MONTH_NORM.get(month, "") if month else ""
            col = f"{yr} {m}".strip() if m else yr

            rows.append({
                "attribute": attribute,
                "country": country,
                "column": col,
                "value": value,
            })

    if not rows:
        return None

    df = pd.DataFrame(rows)
    return df.pivot_table(
        index=["attribute", "country"], columns="column",
        values="value", aggfunc="first",
    ).reset_index()


def _find_ancestor_attr(elem, prefix: str) -> str | None:
    """Walk up the XML tree to find nearest ancestor attribute
    whose name starts with prefix."""
    parent = elem.getparent()
    depth = 0
    while parent is not None and depth < 12:
        for akey, aval in parent.attrib.items():
            if akey.startswith(prefix):
                return aval.strip()
        parent = parent.getparent()
        depth += 1
    return None


# ── TXT Parsing (pre-2011 reports) ──────────────────────────────────

# Page number → commodity key (same as XML sr tags)
TXT_PAGE_MAP: dict[int, str] = {
    11: "US_Wheat",
    12: "US_Corn",
    13: "US_Sorghum_Barley_Oats",
    14: "US_Rice",
    15: "US_Soybeans",
    16: "US_Sugar",
    17: "US_Cotton",
}


def parse_txt_report(filepath: Path) -> dict[str, pd.DataFrame]:
    """Parse a WASDE TXT report into structured DataFrames.

    Returns dict keyed by commodity (e.g. "US_Corn").
    """
    text = filepath.read_text(errors="replace")

    # Split into pages by WASDE-NNN-PP headers
    page_splits = re.split(r'WASDE-\d+-(\d+)', text)
    # page_splits: [preamble, page_num, page_content, page_num, ...]

    pages: dict[int, str] = {}
    for i in range(1, len(page_splits) - 1, 2):
        page_num = int(page_splits[i])
        page_text = page_splits[i + 1]
        pages[page_num] = page_text

    result: dict[str, pd.DataFrame] = {}
    for page_num, commodity_key in TXT_PAGE_MAP.items():
        if page_num not in pages:
            continue
        try:
            df = _parse_txt_page(pages[page_num])
            if df is not None and not df.empty:
                result[commodity_key] = df
        except Exception:
            log.exception(f"Failed to parse TXT page {page_num}")

    log.info(f"Parsed {filepath.name}: {len(result)} commodities")
    return result


def _parse_txt_page(page_text: str) -> pd.DataFrame | None:
    """Parse a single page from a WASDE TXT report.

    TXT format: colon-delimited columns.
    Lines like: 'Beginning stocks    :    540     571     456     456'
    """
    lines = page_text.split("\n")

    # Find year header lines. TXT has two header rows:
    # Line A: "       Item  : 2005/06 : 2006/07 :    2007/08  Projections"
    # Line B: "              :         :  Est.   :  October     November"
    # Sometimes years span two lines, so combine both.
    header_idx = None
    for i, line in enumerate(lines[:15]):
        if re.search(r"\d{4}/\d{2}", line):
            header_idx = i
            break

    if header_idx is None:
        return None

    # Combine header line + next line(s) for full year/month extraction
    header_block = " ".join(
        lines[max(0, header_idx - 1):min(len(lines), header_idx + 3)]
    )
    year_parts = re.findall(r"(\d{4}/\d{2})", header_block)
    # Remove duplicates preserving order
    seen_y: set[str] = set()
    unique_years = []
    for y in year_parts:
        if y not in seen_y:
            seen_y.add(y)
            unique_years.append(y)
    year_parts = unique_years

    sub_line = lines[header_idx + 2] if header_idx + 2 < len(lines) else ""
    if not re.search(r"(January|February|March|April|May|June|July|"
                     r"August|September|October|November|December)", sub_line):
        sub_line = lines[header_idx + 1] if header_idx + 1 < len(lines) else ""
    month_parts = re.findall(
        r"(January|February|March|April|May|June|July|"
        r"August|September|October|November|December)",
        sub_line,
    )

    # Build column names: prior years + projected months
    col_names = []
    if len(year_parts) > 1:
        col_names.extend(year_parts[:-1])  # prior completed years
    last_year = year_parts[-1] if year_parts else ""
    if month_parts:
        for m in month_parts:
            short_m = MONTH_NORM.get(m, m[:3])
            col_names.append(f"{last_year} {short_m}")
    elif last_year:
        col_names.append(last_year)

    if not col_names:
        return None

    # Parse data lines (after header separator ===)
    rows = []
    skip_labels = {
        "million acres", "bushels", "million bushels", "million pounds",
        "1,000 short tons", "1,000 bales", "million metric tons",
        "1,000 cwt", "percent", "area", "",
    }

    in_data = False
    for line in lines[header_idx + 2:]:
        stripped = line.strip()
        if stripped.startswith("="):
            if in_data:
                break  # end of first data block (skip sub-tables)
            in_data = True
            continue
        if not in_data:
            continue
        if not stripped:
            continue
        if stripped.startswith("1/") or stripped.startswith("Note"):
            break

        # Split by colon — label is before first colon, values after
        parts = line.split(":")
        if len(parts) < 2:
            continue

        label = parts[0].strip().rstrip(" 1234/")
        if not label or label.lower() in skip_labels:
            continue

        # Values are in the part after the colon(s), space-separated
        value_text = ":".join(parts[1:])
        nums = re.findall(r"-?[\d,]+\.?\d*", value_text)
        values = []
        for n in nums:
            try:
                values.append(float(n.replace(",", "")))
            except ValueError:
                pass

        if not values:
            continue

        # Take last N values matching our column count
        if len(values) >= len(col_names):
            vals = values[-len(col_names):]
            rows.append({"attribute": label, **dict(zip(col_names, vals))})

    if not rows:
        return None

    return pd.DataFrame(rows)
