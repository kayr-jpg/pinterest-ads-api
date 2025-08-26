#!/usr/bin/env python3
#!/usr/bin/env python3
"""
Pinterest Ads API Server for Vercel - Production Ready v3.0
OAuth2 (auth code + refresh) with auto-refresh + 401 retry
Read-only implementation with comprehensive metrics support
"""

import os
import time
import json
import base64
import logging
import requests
from datetime import datetime, timedelta
from functools import wraps
from urllib.parse import urlencode

from flask import Flask, request, jsonify
from flask_cors import CORS

# -----------------------------------------------------------------------------
# Logging
# -----------------------------------------------------------------------------
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("pinterest-api")

# -----------------------------------------------------------------------------
# Flask
# -----------------------------------------------------------------------------
app = Flask(__name__)
CORS(app)

# -----------------------------------------------------------------------------
# Config / Constants
# -----------------------------------------------------------------------------
# Required envs (4):
APP_ID = os.environ.get("PINTEREST_APP_ID")
APP_SECRET = os.environ.get("PINTEREST_APP_SECRET")
AD_ACCOUNT_ID = os.environ.get("PINTEREST_AD_ACCOUNT_ID")
INITIAL_REFRESH_TOKEN = os.environ.get("PINTEREST_REFRESH_TOKEN")  # one-time paste after OAuth

PINTEREST_API_VERSION = "v5"
PINTEREST_BASE_URL = f"https://api.pinterest.com/{PINTEREST_API_VERSION}"

# OAuth endpoints
OAUTH_AUTHORIZE_URL = "https://www.pinterest.com/oauth"
OAUTH_TOKEN_URL = "https://api.pinterest.com/v5/oauth/token"
REDIRECT_PATH = "/oauth/callback"  # Must be whitelisted in Pinterest app settings

# Rate limiting config
CALLS_PER_MINUTE = 30
MIN_INTERVAL = 60.0 / CALLS_PER_MINUTE
_last_api_call = [0.0]

# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------
def rate_limit(func):
    """Decorator to rate limit API calls."""
    @wraps(func)
    def wrapper(*args, **kwargs):
        elapsed = time.time() - _last_api_call[0]
        wait = MIN_INTERVAL - elapsed
        if wait > 0:
            logger.info(f"Rate limiting: waiting {wait:.2f}s")
            time.sleep(wait)
        result = func(*args, **kwargs)
        _last_api_call[0] = time.time()
        return result
    return wrapper

def safe_api_response(func):
    """Decorator to wrap endpoint exceptions in a JSON error."""
    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            logger.exception(f"API call failed in {func.__name__}: {e}")
            return jsonify({
                "error": True,
                "message": str(e),
                "function": func.__name__,
                "timestamp": datetime.now().isoformat()
            }), 500
    return wrapper

def get_redirect_uri():
    """
    Computes redirect URI. Prefer BASE_URL env if set.
    Otherwise uses X-Forwarded-* headers (Vercel) or request.host.
    """
    base_url = os.environ.get("BASE_URL")
    if base_url:
        return f"{base_url}{REDIRECT_PATH}"
    proto = request.headers.get("X-Forwarded-Proto", "https")
    host = request.headers.get("X-Forwarded-Host") or request.host
    return f"{proto}://{host}{REDIRECT_PATH}"

# -----------------------------------------------------------------------------
# Token Manager
# -----------------------------------------------------------------------------
class TokenManager:
    """
    Handles OAuth 2.0 token lifecycle:
      - exchange authorization code for access/refresh tokens
      - refresh access tokens as needed
      - cache access token in-memory until near-expiry
    Persist refresh_token in env (simplest) or external KV if desired.
    """
    def __init__(self):
        self._access_token = None
        self._access_expiry = 0  # epoch seconds
        self._refresh_token = INITIAL_REFRESH_TOKEN

    def _now(self) -> int:
        return int(time.time())

    def _basic_auth_header(self) -> dict:
        b64 = base64.b64encode(f"{APP_ID}:{APP_SECRET}".encode()).decode()
        return {"Authorization": f"Basic {b64}"}

    def _save_from_token_response(self, payload: dict):
        at = payload.get("access_token")
        if not at:
            raise Exception("Token response missing access_token")
        self._access_token = at
        expires_in = int(payload.get("expires_in", 3600))  # Pinterest usually ~30d, default to 1h
        # Refresh 60s early; also ensure a sane minimum
        self._access_expiry = self._now() + max(expires_in - 60, 300)
        rt = payload.get("refresh_token")
        if rt:
            self._refresh_token = rt
            # If using KV instead of env, persist here.

    def get_access_token(self, force: bool = False) -> str:
        if force or not self._access_token or self._now() >= self._access_expiry:
            self.refresh_access_token()
        return self._access_token

    # --- OAuth Flows ---
    def exchange_code_for_tokens(self, code: str, redirect_uri: str) -> dict:
        data = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
        }
        headers = {**self._basic_auth_header(), "Content-Type": "application/x-www-form-urlencoded"}
        r = requests.post(OAUTH_TOKEN_URL, data=data, headers=headers, timeout=30)
        if r.status_code != 200:
            raise Exception(f"Token exchange failed ({r.status_code}): {r.text}")
        payload = r.json()
        self._save_from_token_response(payload)
        return payload

    def refresh_access_token(self) -> str:
        if not self._refresh_token:
            raise Exception("Missing refresh_token. Run /oauth/start → /oauth/callback once or set PINTEREST_REFRESH_TOKEN.")
        data = {"grant_type": "refresh_token", "refresh_token": self._refresh_token}
        headers = {**self._basic_auth_header(), "Content-Type": "application/x-www-form-urlencoded"}
        r = requests.post(OAUTH_TOKEN_URL, data=data, headers=headers, timeout=30)
        if r.status_code != 200:
            raise Exception(f"Refresh failed ({r.status_code}): {r.text}")
        payload = r.json()
        self._save_from_token_response(payload)
        return self._access_token

token_manager = TokenManager()

def _auth_headers() -> dict:
    at = token_manager.get_access_token()
    return {"Authorization": f"Bearer {at}", "Content-Type": "application/json"}

# -----------------------------------------------------------------------------
# Pinterest Metrics (unchanged from your list, trimmed duplicates if any)
# -----------------------------------------------------------------------------
PINTEREST_METRICS = {
    "spend": "SPEND_IN_DOLLAR",
    "spend_micro": "SPEND_IN_MICRO_DOLLAR",
    "impressions": "PAID_IMPRESSION",
    "impressions_gross": "IMPRESSION_1_GROSS",
    "clicks": "CLICKTHROUGH_1",
    "total_clicks": "TOTAL_CLICKTHROUGH",
    "ctr": "CTR",
    "cpm": "CPM_IN_DOLLAR",
    "cpm_micro": "CPM_IN_MICRO_DOLLAR",
    "cpc": "ECPC_IN_DOLLAR",
    "cpc_micro": "ECPC_IN_MICRO_DOLLAR",
    "engagement": "TOTAL_ENGAGEMENT",
    "engagement_rate": "ENGAGEMENT_RATE",
    "saves": "REPIN_1",
    "save_rate": "REPIN_RATE",
    "pin_clicks": "PIN_CLICK",
    "outbound_clicks": "OUTBOUND_CLICK_1",
    "total_saves": "TOTAL_REPIN_RATE",
    "conversions": "TOTAL_CONVERSIONS",
    "conversions_checkout": "TOTAL_CHECKOUT",
    "conversions_lead": "TOTAL_LEAD",
    "conversions_signup": "TOTAL_SIGNUP",
    "conversions_page_visit": "TOTAL_PAGE_VISIT",
    "conversions_add_to_cart": "TOTAL_ADD_TO_CART",
    "conversions_custom": "TOTAL_CUSTOM",
    "cost_per_conversion": "COST_PER_CONVERSION",
    "cost_per_lead": "COST_PER_LEAD",
    "cost_per_checkout": "WEB_CHECKOUT_COST_PER_ACTION",
    "cost_per_page_visit": "PAGE_VISIT_COST_PER_ACTION",
    "roas": "CHECKOUT_ROAS",
    "roas_custom": "CUSTOM_ROAS",
    "roas_page_visit": "PAGE_VISIT_ROAS",
    "video_views": "TOTAL_VIDEO_MRC_VIEWS",
    "video_starts": "TOTAL_VIDEO_P0_COMBINED",
    "video_25_complete": "TOTAL_VIDEO_P25_COMBINED",
    "video_50_complete": "TOTAL_VIDEO_P50_COMBINED",
    "video_75_complete": "TOTAL_VIDEO_P75_COMBINED",
    "video_95_complete": "TOTAL_VIDEO_P95_COMBINED",
    "video_100_complete": "TOTAL_VIDEO_P100_COMPLETE",
    "video_avg_watch_time": "TOTAL_VIDEO_AVG_WATCHTIME_IN_SECOND",
    "video_3sec_views": "TOTAL_VIDEO_3SEC_VIEWS",
    "frequency": "TOTAL_IMPRESSION_FREQUENCY",
    "reach": "TOTAL_IMPRESSION_USER",
    "web_sessions": "TOTAL_WEB_SESSIONS"
}

# -----------------------------------------------------------------------------
# HTTP layer to Pinterest with auto-refresh + retry
# -----------------------------------------------------------------------------
@rate_limit
def make_pinterest_request(method: str, endpoint: str, params: dict = None, data: dict = None, max_retries=3):
    if params is None:
        params = {}
    url = f"{PINTEREST_BASE_URL}/{endpoint}"

    for attempt in range(max_retries):
        try:
            headers = _auth_headers()
            logger.info(f"API Attempt {attempt+1}: {method} {endpoint}")
            if method == "GET":
                resp = requests.get(url, params=params, headers=headers, timeout=30)
            elif method == "POST":
                resp = requests.post(url, json=data, headers=headers, timeout=30)
            elif method == "PATCH":
                resp = requests.patch(url, json=data, headers=headers, timeout=30)
            elif method == "DELETE":
                resp = requests.delete(url, headers=headers, timeout=30)
            else:
                raise Exception(f"Unsupported method {method}")

            code = resp.status_code
            logger.info(f"Pinterest response: {code}")
            if code in (200, 201):
                return resp.json()
            if code == 204:
                return {"success": True, "message": "Operation completed successfully"}
            if code == 401:
                # Try exactly once to refresh on 401
                if attempt == 0:
                    logger.warning("401 Unauthorized. Forcing refresh then retrying.")
                    token_manager.get_access_token(force=True)
                    continue
                msg = resp.json().get("message", "Authentication failed") if resp.content else "Authentication failed"
                raise Exception(f"Authentication error after refresh: {msg}")
            if code == 429:
                wait_time = min(2 ** attempt * 60, 300)
                logger.warning(f"Rate limited. Waiting {wait_time}s before retry.")
                time.sleep(wait_time)
                continue

            # Other errors
            resp.raise_for_status()

        except requests.exceptions.HTTPError as e:
            err_json = {}
            try:
                err_json = resp.json() if resp.content else {}
            except Exception:
                pass
            err_msg = err_json.get("message", str(e))
            logger.error(f"HTTP error {resp.status_code}: {err_msg}")
            raise Exception(f"Pinterest API error ({resp.status_code}): {err_msg}")
        except requests.exceptions.Timeout:
            wait_time = 30 * (attempt + 1)
            logger.warning(f"Timeout. Waiting {wait_time}s then retry.")
            time.sleep(wait_time)
            continue
        except Exception as e:
            logger.error(f"Unexpected error: {e}")
            if attempt < max_retries - 1:
                time.sleep(10)
                continue
            raise

# -----------------------------------------------------------------------------
# Utility: dates + defaults
# -----------------------------------------------------------------------------
def get_date_range(date_preset: str):
    today = datetime.now()
    if date_preset == "TODAY":
        start = end = today.strftime("%Y-%m-%d")
    elif date_preset == "YESTERDAY":
        y = today - timedelta(days=1)
        start = end = y.strftime("%Y-%m-%d")
    elif date_preset == "LAST_7_DAYS":
        start = (today - timedelta(days=7)).strftime("%Y-%m-%d"); end = today.strftime("%Y-%m-%d")
    elif date_preset == "LAST_14_DAYS":
        start = (today - timedelta(days=14)).strftime("%Y-%m-%d"); end = today.strftime("%Y-%m-%d")
    elif date_preset == "LAST_30_DAYS":
        start = (today - timedelta(days=30)).strftime("%Y-%m-%d"); end = today.strftime("%Y-%m-%d")
    else:
        start = (today - timedelta(days=7)).strftime("%Y-%m-%d"); end = today.strftime("%Y-%m-%d")
    return start, end

def get_default_metrics(level="campaign"):
    base = [
        "SPEND_IN_DOLLAR","PAID_IMPRESSION","CLICKTHROUGH_1","CTR",
        "CPM_IN_DOLLAR","ECPC_IN_DOLLAR","TOTAL_ENGAGEMENT",
        "REPIN_1","REPIN_RATE","OUTBOUND_CLICK_1"
    ]
    conversions = ["TOTAL_CONVERSIONS","TOTAL_CHECKOUT","TOTAL_LEAD","TOTAL_SIGNUP","TOTAL_PAGE_VISIT","COST_PER_LEAD"]
    if level == "video":
        video = [
            "TOTAL_VIDEO_MRC_VIEWS","TOTAL_VIDEO_P0_COMBINED","TOTAL_VIDEO_P25_COMBINED",
            "TOTAL_VIDEO_P50_COMBINED","TOTAL_VIDEO_P75_COMBINED","TOTAL_VIDEO_P100_COMPLETE",
            "TOTAL_VIDEO_AVG_WATCHTIME_IN_SECOND"
        ]
        return base + video
    return base + conversions

# -----------------------------------------------------------------------------
# OAuth endpoints (one-time bootstrap)
# -----------------------------------------------------------------------------
@app.route("/oauth/start")
def oauth_start():
    """Start OAuth to mint the first refresh_token."""
    if not APP_ID or not APP_SECRET:
        return jsonify({"error": True, "message": "APP_ID/APP_SECRET missing"}), 400
    redirect_uri = get_redirect_uri()
    params = {
        "client_id": APP_ID,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "ads:read",  # add more scopes if you need them later
        "state": os.urandom(12).hex(),
    }
    return jsonify({
        "authorize_url": f"{OAUTH_AUTHORIZE_URL}?{urlencode(params)}",
        "note": "Open authorize_url in a browser, approve, you'll be redirected to /oauth/callback"
    })

@app.route(REDIRECT_PATH)
def oauth_callback():
    """Handle Pinterest redirect, exchange code for tokens."""
    if request.args.get("error"):
        return jsonify({"error": True, "message": request.args.get("error")}), 400
    code = request.args.get("code")
    if not code:
        return jsonify({"error": True, "message": "Missing `code` param"}), 400
    redirect_uri = get_redirect_uri()
    payload = token_manager.exchange_code_for_tokens(code, redirect_uri)
    # You should copy payload["refresh_token"] into your env (PINTEREST_REFRESH_TOKEN) for persistence.
    return jsonify({
        "message": "OAuth complete. Store refresh_token for persistence.",
        "received": {
            "access_token_preview": (payload.get("access_token") or "")[:8] + "...",
            "refresh_token_preview": (payload.get("refresh_token") or "")[:8] + "...",
            "expires_in": payload.get("expires_in"),
        }
    })

# -----------------------------------------------------------------------------
# API: Health / Info
# -----------------------------------------------------------------------------
@app.route("/")
def health_check():
    return jsonify({
        "status": "Pinterest Ads API is running",
        "version": "3.0.0",
        "timestamp": datetime.now().isoformat(),
        "features": [
            "✅ OAuth + refresh with 401 retry",
            "✅ Campaign / AdGroup / Ad analytics",
            "✅ Conversions & video metrics",
            "✅ Placement & interest insights",
            "✅ Pin performance",
            "✅ Rate limiting & error handling",
            "✅ Custom date ranges"
        ],
        "endpoints": {
            "health": "/",
            "oauth_start": "/oauth/start",
            "oauth_callback": REDIRECT_PATH,
            "test_connection": "/test",
            "ad_account_info": "/account",
            "campaigns": "/campaigns",
            "campaign_analytics": "/campaigns/<campaign_id>/analytics",
            "ad_groups": "/campaigns/<campaign_id>/ad-groups",
            "ad_group_analytics": "/ad-groups/<ad_group_id>/analytics",
            "ads": "/ad-groups/<ad_group_id>/ads",
            "ad_analytics": "/ads/<ad_id>/analytics",
            "account_analytics": "/account/analytics",
            "audiences": "/audiences",
            "keywords": "/ad-groups/<ad_group_id>/keywords",
            "conversion_tags": "/conversion-tags",
            "video_analytics": "/campaigns/<campaign_id>/video-analytics",
            "placement_insights": "/campaigns/<campaign_id>/placement-insights",
            "interest_analytics": "/campaigns/<campaign_id>/interest-analytics",
            "pin_performance": "/pin-performance"
        },
        "env_check": {
            "PINTEREST_APP_ID": "✅" if APP_ID else "❌",
            "PINTEREST_APP_SECRET": "✅" if APP_SECRET else "❌",
            "PINTEREST_AD_ACCOUNT_ID": "✅" if AD_ACCOUNT_ID else "❌",
            "PINTEREST_REFRESH_TOKEN": "✅" if INITIAL_REFRESH_TOKEN else "❌ (run /oauth/start → /oauth/callback & set it)"
        }
    })

@app.route("/test")
@safe_api_response
def test_connection():
    """Ping user account + ad account using auto-refreshed access token."""
    user = make_pinterest_request("GET", "user_account")
    acct = make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}")
    return jsonify({
        "connection_status": "✅ Connected",
        "user_info": {"username": user.get("username"), "account_type": user.get("account_type")},
        "ad_account_info": {
            "id": acct.get("id"),
            "name": acct.get("name"),
            "currency": acct.get("currency"),
            "country": acct.get("country"),
            "permissions": acct.get("permissions", [])
        },
        "api_version": PINTEREST_API_VERSION,
        "rate_limit": f"{CALLS_PER_MINUTE}/min"
    })

# -----------------------------------------------------------------------------
# Core Business Endpoints (your originals, updated to use AD_ACCOUNT_ID)
# -----------------------------------------------------------------------------
@app.route("/account")
@safe_api_response
def get_ad_account_info():
    return jsonify(make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}"))

@app.route("/campaigns")
@safe_api_response
def get_campaigns():
    entity_statuses = request.args.get("entity_statuses", "ACTIVE,PAUSED").split(",")
    limit = int(request.args.get("limit", 25))
    params = {"entity_statuses": ",".join(entity_statuses), "page_size": limit}
    resp = make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}/campaigns", params=params)
    campaigns = [{
        "id": c.get("id"),
        "name": c.get("name"),
        "status": c.get("status"),
        "objective_type": c.get("objective_type"),
        "daily_spend_cap": c.get("daily_spend_cap"),
        "daily_spend_cap_formatted": f"${c.get('daily_spend_cap', 0)/1_000_000:.2f}" if c.get("daily_spend_cap") else "No daily cap",
        "lifetime_spend_cap": c.get("lifetime_spend_cap"),
        "lifetime_spend_cap_formatted": f"${c.get('lifetime_spend_cap', 0)/1_000_000:.2f}" if c.get("lifetime_spend_cap") else "No lifetime cap",
        "created_time": c.get("created_time"),
        "updated_time": c.get("updated_time"),
    } for c in resp.get("items", [])]
    return jsonify({"total_campaigns": len(campaigns), "campaigns": campaigns})

@app.route("/campaigns/<campaign_id>/analytics")
@safe_api_response
def get_campaign_analytics(campaign_id):
    start = request.args.get("start_date"); end = request.args.get("end_date")
    if not start or not end:
        start, end = get_date_range(request.args.get("date_preset", "LAST_7_DAYS"))
    gran = request.args.get("granularity", "DAY")
    metrics = request.args.get("metrics")
    metrics = metrics.split(",") if metrics else get_default_metrics("campaign")
    params = {"start_date": start, "end_date": end, "columns": ",".join(metrics), "granularity": gran}
    resp = make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}/campaigns/analytics",
                                  params={**params, "campaign_ids": campaign_id})
    summary = {"campaign_id": campaign_id, "date_range": f"{start} to {end}", "granularity": gran,
               "daily_data": resp, "totals": {}, "averages": {}}
    if resp:
        for m in metrics:
            vals = [float(d.get(m, 0)) for d in resp if d.get(m) is not None]
            if vals:
                summary["totals"][m] = sum(vals)
                summary["averages"][m] = sum(vals) / len(vals)
        if "SPEND_IN_DOLLAR" in summary["totals"]:
            summary["totals"]["SPEND_IN_DOLLAR_FORMATTED"] = f"${summary['totals']['SPEND_IN_DOLLAR']:.2f}"
        if summary["totals"].get("PAID_IMPRESSION", 0) > 0 and "CLICKTHROUGH_1" in summary["totals"]:
            summary["calculated_ctr"] = (summary["totals"]["CLICKTHROUGH_1"] / summary["totals"]["PAID_IMPRESSION"]) * 100
    return jsonify(summary)

@app.route("/campaigns/<campaign_id>/ad-groups")
@safe_api_response
def get_ad_groups(campaign_id):
    entity_statuses = request.args.get("entity_statuses", "ACTIVE,PAUSED").split(",")
    limit = int(request.args.get("limit", 50))
    params = {"campaign_ids": campaign_id, "entity_statuses": ",".join(entity_statuses), "page_size": limit}
    resp = make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}/ad_groups", params=params)
    ags = [{
        "id": ag.get("id"),
        "name": ag.get("name"),
        "status": ag.get("status"),
        "campaign_id": ag.get("campaign_id"),
        "budget_in_micro_currency": ag.get("budget_in_micro_currency"),
        "budget_formatted": f"${ag.get('budget_in_micro_currency',0)/1_000_000:.2f}" if ag.get("budget_in_micro_currency") else "No budget",
        "bid_in_micro_currency": ag.get("bid_in_micro_currency"),
        "bid_formatted": f"${ag.get('bid_in_micro_currency',0)/1_000_000:.2f}" if ag.get("bid_in_micro_currency") else "Auto-bid",
        "optimization_goal_metadata": ag.get("optimization_goal_metadata"),
        "targeting_spec": ag.get("targeting_spec"),
        "created_time": ag.get("created_time"),
        "updated_time": ag.get("updated_time")
    } for ag in resp.get("items", [])]
    return jsonify({"campaign_id": campaign_id, "total_ad_groups": len(ags), "ad_groups": ags})

@app.route("/ad-groups/<ad_group_id>/analytics")
@safe_api_response
def get_ad_group_analytics(ad_group_id):
    start = request.args.get("start_date"); end = request.args.get("end_date")
    if not start or not end:
        start, end = get_date_range(request.args.get("date_preset", "LAST_7_DAYS"))
    gran = request.args.get("granularity", "DAY")
    metrics = request.args.get("metrics")
    metrics = metrics.split(",") if metrics else get_default_metrics("ad_group")
    params = {"start_date": start, "end_date": end, "columns": ",".join(metrics), "granularity": gran, "ad_group_ids": ad_group_id}
    resp = make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}/ad_groups/analytics", params=params)
    summary = {"ad_group_id": ad_group_id, "date_range": f"{start} to {end}", "granularity": gran, "analytics": resp, "totals": {}, "averages": {}}
    if resp:
        for m in metrics:
            vals = [float(d.get(m, 0)) for d in resp if d.get(m) is not None]
            if vals:
                summary["totals"][m] = sum(vals)
                summary["averages"][m] = sum(vals) / len(vals)
    return jsonify(summary)

@app.route("/ad-groups/<ad_group_id>/ads")
@safe_api_response
def get_ads(ad_group_id):
    entity_statuses = request.args.get("entity_statuses", "ACTIVE,PAUSED").split(",")
    limit = int(request.args.get("limit", 50))
    params = {"ad_group_ids": ad_group_id, "entity_statuses": ",".join(entity_statuses), "page_size": limit}
    resp = make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}/ads", params=params)
    ads = [{
        "id": ad.get("id"),
        "ad_group_id": ad.get("ad_group_id"),
        "name": ad.get("name"),
        "status": ad.get("status"),
        "creative_type": ad.get("creative_type"),
        "pin_id": ad.get("pin_id"),
        "destination_url": ad.get("destination_url"),
        "click_tracking_url": ad.get("click_tracking_url"),
        "created_time": ad.get("created_time"),
        "updated_time": ad.get("updated_time")
    } for ad in resp.get("items", [])]
    breakdown = {}
    for ad in ads:
        ct = ad.get("creative_type", "Unknown")
        breakdown[ct] = breakdown.get(ct, 0) + 1
    return jsonify({"ad_group_id": ad_group_id, "total_ads": len(ads), "ads": ads, "creative_type_breakdown": breakdown})

@app.route("/ads/<ad_id>/analytics")
@safe_api_response
def get_ad_analytics(ad_id):
    start = request.args.get("start_date"); end = request.args.get("end_date")
    if not start or not end:
        start, end = get_date_range(request.args.get("date_preset", "LAST_7_DAYS"))
    gran = request.args.get("granularity", "DAY")
    metrics = request.args.get("metrics")
    metrics = metrics.split(",") if metrics else get_default_metrics("ad")
    params = {"start_date": start, "end_date": end, "columns": ",".join(metrics), "granularity": gran, "ad_ids": ad_id}
    resp = make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}/ads/analytics", params=params)
    summary = {"ad_id": ad_id, "date_range": f"{start} to {end}", "granularity": gran, "analytics": resp, "totals": {}, "averages": {}}
    if resp:
        for m in metrics:
            vals = [float(d.get(m, 0)) for d in resp if d.get(m) is not None]
            if vals:
                summary["totals"][m] = sum(vals)
                summary["averages"][m] = sum(vals) / len(vals)
    return jsonify(summary)

@app.route("/account/analytics")
@safe_api_response
def get_account_analytics():
    start = request.args.get("start_date"); end = request.args.get("end_date")
    if not start or not end:
        start, end = get_date_range(request.args.get("date_preset", "LAST_7_DAYS"))
    gran = request.args.get("granularity", "DAY")
    metrics = request.args.get("metrics")
    metrics = metrics.split(",") if metrics else get_default_metrics("account")
    params = {"start_date": start, "end_date": end, "columns": ",".join(metrics), "granularity": gran}
    resp = make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}/analytics", params=params)
    summary = {"date_range": f"{start} to {end}", "granularity": gran, "daily_data": resp, "totals": {}, "averages": {}}
    if resp:
        for m in metrics:
            vals = [float(d.get(m, 0)) for d in resp if d.get(m) is not None]
            if vals:
                summary["totals"][m] = sum(vals)
                summary["averages"][m] = sum(vals) / len(vals)
        if "SPEND_IN_DOLLAR" in summary["totals"]:
            summary["totals"]["SPEND_IN_DOLLAR_FORMATTED"] = f"${summary['totals']['SPEND_IN_DOLLAR']:.2f}"
            summary["averages"]["SPEND_IN_DOLLAR_FORMATTED"] = f"${summary['averages']['SPEND_IN_DOLLAR']:.2f}"
    return jsonify(summary)

@app.route("/campaigns/<campaign_id>/video-analytics")
@safe_api_response
def get_video_analytics(campaign_id):
    start = request.args.get("start_date"); end = request.args.get("end_date")
    if not start or not end:
        start, end = get_date_range(request.args.get("date_preset", "LAST_7_DAYS"))
    video_metrics = get_default_metrics("video")
    params = {"start_date": start, "end_date": end, "columns": ",".join(video_metrics), "granularity": "DAY", "campaign_ids": campaign_id}
    resp = make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}/campaigns/analytics", params=params)
    summary = {"campaign_id": campaign_id, "date_range": f"{start} to {end}", "video_analytics": resp,
               "video_performance_summary": {}, "completion_funnel": {}}
    if resp:
        total_starts = sum(float(d.get("TOTAL_VIDEO_P0_COMBINED", 0)) for d in resp)
        total_25 = sum(float(d.get("TOTAL_VIDEO_P25_COMBINED", 0)) for d in resp)
        total_50 = sum(float(d.get("TOTAL_VIDEO_P50_COMBINED", 0)) for d in resp)
        total_75 = sum(float(d.get("TOTAL_VIDEO_P75_COMBINED", 0)) for d in resp)
        total_95 = sum(float(d.get("TOTAL_VIDEO_P95_COMBINED", 0)) for d in resp)
        total_100 = sum(float(d.get("TOTAL_VIDEO_P100_COMPLETE", 0)) for d in resp)
        summary["video_performance_summary"] = {
            "total_video_starts": int(total_starts),
            "total_video_views": sum(float(d.get("TOTAL_VIDEO_MRC_VIEWS", 0)) for d in resp),
            "average_watch_time_seconds": (sum(float(d.get("TOTAL_VIDEO_AVG_WATCHTIME_IN_SECOND", 0)) for d in resp) / len(resp)) if resp else 0,
            "total_spend": sum(float(d.get("SPEND_IN_DOLLAR", 0)) for d in resp)
        }
        if total_starts > 0:
            summary["completion_funnel"] = {
                "25_percent": {"count": int(total_25), "rate": f"{(total_25/total_starts*100):.2f}%"},
                "50_percent": {"count": int(total_50), "rate": f"{(total_50/total_starts*100):.2f}%"},
                "75_percent": {"count": int(total_75), "rate": f"{(total_75/total_starts*100):.2f}%"},
                "95_percent": {"count": int(total_95), "rate": f"{(total_95/total_starts*100):.2f}%"},
                "100_percent": {"count": int(total_100), "rate": f"{(total_100/total_starts*100):.2f}%"},
            }
    return jsonify(summary)

@app.route("/campaigns/<campaign_id>/placement-insights")
@safe_api_response
def get_placement_insights(campaign_id):
    start = request.args.get("start_date"); end = request.args.get("end_date")
    if not start or not end:
        start, end = get_date_range(request.args.get("date_preset", "LAST_7_DAYS"))

    metrics = ["SPEND_IN_DOLLAR","PAID_IMPRESSION","CLICKTHROUGH_1","CTR","CPM_IN_DOLLAR","ECPC_IN_DOLLAR","TOTAL_CONVERSIONS","REPIN_1"]

    # fetch ad groups for device targeting snapshot
    ad_groups_params = {"campaign_ids": campaign_id, "entity_statuses": "ACTIVE,PAUSED", "page_size": 100}
    ad_groups_resp = make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}/ad_groups", params=ad_groups_params)

    device_breakdown = {"all_devices": {"ad_groups": [], "metrics": {}},
                        "mobile": {"ad_groups": [], "metrics": {}},
                        "desktop": {"ad_groups": [], "metrics": {}},
                        "tablet": {"ad_groups": [], "metrics": {}}}

    for ag in ad_groups_resp.get("items", []):
        spec = ag.get("targeting_spec", {}) or {}
        apps = spec.get("APPTYPE", [])
        if "web" in apps and any(m in apps for m in ["web_mobile","iphone","android_mobile"]):
            device_breakdown["all_devices"]["ad_groups"].append(ag.get("id"))
        elif "web" in apps:
            device_breakdown["desktop"]["ad_groups"].append(ag.get("id"))
        elif any(m in apps for m in ["web_mobile","iphone","android_mobile"]):
            device_breakdown["mobile"]["ad_groups"].append(ag.get("id"))
        elif any(t in apps for t in ["ipad","android_tablet"]):
            device_breakdown["tablet"]["ad_groups"].append(ag.get("id"))

    params = {"start_date": start, "end_date": end, "columns": ",".join(metrics), "granularity": "TOTAL"}
    camp_resp = make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}/campaigns/analytics",
                                       params={**params, "campaign_ids": campaign_id})

    result = {
        "campaign_id": campaign_id,
        "date_range": f"{start} to {end}",
        "placement_breakdown": {
            "targeting_analysis": {
                "all_devices_ad_groups": len(device_breakdown["all_devices"]["ad_groups"]),
                "mobile_only_ad_groups": len(device_breakdown["mobile"]["ad_groups"]),
                "desktop_only_ad_groups": len(device_breakdown["desktop"]["ad_groups"]),
                "tablet_only_ad_groups": len(device_breakdown["tablet"]["ad_groups"])
            },
            "campaign_totals": camp_resp[0] if camp_resp else {},
            "insights": []
        }
    }

    if camp_resp and camp_resp[0]:
        t = camp_resp[0]
        result["placement_breakdown"]["insights"] = [
            f"Campaign spend ${t.get('SPEND_IN_DOLLAR', 0):.2f}",
            f"Average CTR: {t.get('CTR', 0):.2f}%",
            f"{len(device_breakdown['all_devices']['ad_groups'])} ad groups target all devices",
            "Consider device-specific optimizations if CTR varies by device."
        ]
    return jsonify(result)

@app.route("/campaigns/<campaign_id>/interest-analytics")
@safe_api_response
def get_interest_analytics(campaign_id):
    start = request.args.get("start_date"); end = request.args.get("end_date")
    if not start or not end:
        start, end = get_date_range(request.args.get("date_preset", "LAST_7_DAYS"))

    ad_groups_params = {"campaign_ids": campaign_id, "entity_statuses": "ACTIVE,PAUSED", "page_size": 100}
    ag_resp = make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}/ad_groups", params=ad_groups_params)

    interest_breakdown = {}
    ag_to_interests = {}

    for ag in ag_resp.get("items", []):
        ag_id = ag.get("id")
        spec = ag.get("targeting_spec", {}) or {}
        interests = spec.get("INTEREST", [])
        ag_to_interests[ag_id] = interests
        for iid in interests:
            interest_breakdown.setdefault(iid, {"ad_groups": [], "metrics": {}})
            interest_breakdown[iid]["ad_groups"].append(ag_id)

    if ag_to_interests:
        metrics = ["SPEND_IN_DOLLAR","PAID_IMPRESSION","CLICKTHROUGH_1","CTR","CPM_IN_DOLLAR","ECPC_IN_DOLLAR","TOTAL_CONVERSIONS","REPIN_1","REPIN_RATE"]
        params = {"start_date": start, "end_date": end, "columns": ",".join(metrics), "granularity": "TOTAL",
                  "ad_group_ids": ",".join(ag_to_interests.keys())}
        resp = make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}/ad_groups/analytics", params=params)
        for row in resp or []:
            ag_id = row.get("AD_GROUP_ID")
            if ag_id in ag_to_interests:
                for iid in ag_to_interests[ag_id]:
                    for m in metrics:
                        interest_breakdown[iid]["metrics"][m] = interest_breakdown[iid]["metrics"].get(m, 0) + float(row.get(m, 0))

    perf = []
    for iid, data in interest_breakdown.items():
        m = data["metrics"]
        if m.get("PAID_IMPRESSION", 0) > 0:
            perf.append({
                "interest_id": iid,
                "ad_groups_count": len(data["ad_groups"]),
                "spend": f"${m.get('SPEND_IN_DOLLAR', 0):.2f}",
                "impressions": int(m.get("PAID_IMPRESSION", 0)),
                "clicks": int(m.get("CLICKTHROUGH_1", 0)),
                "ctr": f"{m.get('CTR', 0):.2f}%",
                "conversions": int(m.get("TOTAL_CONVERSIONS", 0)),
                "save_rate": f"{m.get('REPIN_RATE', 0):.2f}%"
            })
    perf.sort(key=lambda x: float(x["spend"].strip("$")), reverse=True)

    result = {
        "campaign_id": campaign_id,
        "date_range": f"{start} to {end}",
        "interest_analytics": {
            "total_interests_targeted": len(interest_breakdown),
            "performance_by_interest": perf[:10],
            "insights": []
        }
    }
    if perf:
        best_ctr = max(perf, key=lambda x: float(x["ctr"].strip("%")))
        result["interest_analytics"]["insights"] = [
            f"Targets {len(interest_breakdown)} interest segments",
            f"Best CTR interest: {best_ctr['interest_id']} ({best_ctr['ctr']})",
            "Consider budget shifts toward top CTR interests."
        ]
    return jsonify(result)

@app.route("/pin-performance")
@safe_api_response
def get_pin_performance():
    campaign_id = request.args.get("campaign_id")
    ad_group_id = request.args.get("ad_group_id")
    limit = int(request.args.get("limit", 20))
    start = request.args.get("start_date"); end = request.args.get("end_date")
    if not start or not end:
        start, end = get_date_range(request.args.get("date_preset", "LAST_7_DAYS"))

    if ad_group_id:
        ads_params = {"ad_group_ids": ad_group_id, "entity_statuses": "ACTIVE,PAUSED", "page_size": limit}
    elif campaign_id:
        ag_params = {"campaign_ids": campaign_id, "entity_statuses": "ACTIVE,PAUSED", "page_size": 100}
        ag_resp = make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}/ad_groups", params=ag_params)
        ag_ids = [ag.get("id") for ag in ag_resp.get("items", [])]
        if not ag_ids:
            return jsonify({"error": "No ad groups found for the specified campaign"})
        ads_params = {"ad_group_ids": ",".join(ag_ids[:10]), "entity_statuses": "ACTIVE,PAUSED", "page_size": limit}
    else:
        ads_params = {"entity_statuses": "ACTIVE", "page_size": limit}

    ads_resp = make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}/ads", params=ads_params)

    metrics = ["SPEND_IN_DOLLAR","PAID_IMPRESSION","CLICKTHROUGH_1","CTR","REPIN_1","REPIN_RATE","TOTAL_ENGAGEMENT","TOTAL_CONVERSIONS","ECPC_IN_DOLLAR"]
    pin_perf = []
    for ad in ads_resp.get("items", []):
        ad_id = ad.get("id"); pin_id = ad.get("pin_id")
        if not pin_id:
            continue
        params = {"start_date": start, "end_date": end, "columns": ",".join(metrics), "granularity": "TOTAL", "ad_ids": ad_id}
        ar = make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}/ads/analytics", params=params)
        if ar and ar[0]:
            d = ar[0]
            pin_perf.append({
                "pin_id": pin_id,
                "ad_id": ad_id,
                "ad_name": ad.get("name"),
                "creative_type": ad.get("creative_type"),
                "status": ad.get("status"),
                "metrics": {
                    "spend": f"${d.get('SPEND_IN_DOLLAR', 0):.2f}",
                    "impressions": int(d.get("PAID_IMPRESSION", 0)),
                    "clicks": int(d.get("CLICKTHROUGH_1", 0)),
                    "ctr": f"{d.get('CTR', 0):.3f}%",
                    "saves": int(d.get("REPIN_1", 0)),
                    "save_rate": f"{d.get('REPIN_RATE', 0):.2f}%",
                    "pin_clicks": int(d.get("PIN_CLICK", 0) or 0),
                    "engagement": int(d.get("TOTAL_ENGAGEMENT", 0)),
                    "conversions": int(d.get("TOTAL_CONVERSIONS", 0)),
                    "cpc": f"${d.get('ECPC_IN_DOLLAR', 0):.2f}"
                }
            })

    pin_perf.sort(key=lambda x: float(x["metrics"]["spend"].strip("$")), reverse=True)
    total_spend = sum(float(p["metrics"]["spend"].strip("$")) for p in pin_perf)
    total_impr = sum(p["metrics"]["impressions"] for p in pin_perf)
    total_clicks = sum(p["metrics"]["clicks"] for p in pin_perf)
    total_saves = sum(p["metrics"]["saves"] for p in pin_perf)

    result = {
        "date_range": f"{start} to {end}",
        "filters": {"campaign_id": campaign_id, "ad_group_id": ad_group_id},
        "pin_performance_summary": {
            "total_pins_analyzed": len(pin_perf),
            "total_spend": f"${total_spend:.2f}",
            "total_impressions": f"{total_impr:,}",
            "total_clicks": f"{total_clicks:,}",
            "total_saves": f"{total_saves:,}",
            "average_ctr": f"{(total_clicks/total_impr*100):.2f}%" if total_impr > 0 else "0%"
        },
        "top_performing_pins": pin_perf[:limit],
        "insights": []
    }
    if pin_perf:
        best_ctr = max(pin_perf, key=lambda x: float(x["metrics"]["ctr"].strip("%")))
        best_save = max(pin_perf, key=lambda x: float(x["metrics"]["save_rate"].strip("%")))
        result["insights"] = [
            f"Best CTR: {best_ctr['ad_name']} ({best_ctr['metrics']['ctr']})",
            f"Best Save Rate: {best_save['ad_name']} ({best_save['metrics']['save_rate']})",
            f"Video pins: {len([p for p in pin_perf if p['creative_type']=='VIDEO'])}/{len(pin_perf)}",
            "Consider iterating top creatives and reallocating budget."
        ]
    return jsonify(result)

@app.route("/audiences")
@safe_api_response
def get_audiences():
    limit = int(request.args.get("limit", 25))
    resp = make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}/audiences", params={"page_size": limit})
    audiences = [{
        "id": a.get("id"),
        "name": a.get("name"),
        "audience_type": a.get("audience_type"),
        "size": a.get("size"),
        "status": a.get("status"),
        "type": a.get("type"),
        "created_time": a.get("created_timestamp"),
        "updated_time": a.get("updated_time")
    } for a in resp.get("items", [])]
    return jsonify({"total_audiences": len(audiences), "audiences": audiences})

@app.route("/ad-groups/<ad_group_id>/keywords")
@safe_api_response
def get_keywords(ad_group_id):
    limit = int(request.args.get("limit", 100))
    resp = make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}/keywords", params={"ad_group_id": ad_group_id, "page_size": limit})
    kws = [{
        "id": k.get("id"),
        "value": k.get("value"),
        "match_type": k.get("match_type"),
        "bid": k.get("bid"),
        "bid_formatted": f"${k.get('bid',0)/1_000_000:.2f}" if k.get("bid") else "Auto-bid"
    } for k in resp.get("items", [])]
    return jsonify({"ad_group_id": ad_group_id, "total_keywords": len(kws), "keywords": kws})

@app.route("/conversion-tags")
@safe_api_response
def get_conversion_tags():
    resp = make_pinterest_request("GET", f"ad_accounts/{AD_ACCOUNT_ID}/conversion_tags")
    tags = [{
        "id": t.get("id"),
        "name": t.get("name"),
        "status": t.get("status"),
        "version": t.get("version"),
        "configs": t.get("configs"),
        "last_fired_time": t.get("last_fired_time_ms")
    } for t in resp.get("items", [])]
    return jsonify({"total_tags": len(tags), "conversion_tags": tags})

# Error handlers
@app.errorhandler(404)
def not_found(error):
    return jsonify({
        "error": True,
        "message": "Endpoint not found",
        "available_endpoints": [
            "/",
            "/test",
            "/account",
            "/campaigns",
            "/campaigns/<campaign_id>/analytics",
            "/campaigns/<campaign_id>/ad-groups",
            "/ad-groups/<ad_group_id>/analytics",
            "/ad-groups/<ad_group_id>/ads",
            "/ads/<ad_id>/analytics",
            "/account/analytics",
            "/audiences",
            "/ad-groups/<ad_group_id>/keywords",
            "/conversion-tags",
            "/campaigns/<campaign_id>/video-analytics",
            "/campaigns/<campaign_id>/placement-insights",
            "/campaigns/<campaign_id>/interest-analytics",
            "/pin-performance"
        ]
    }), 404

@app.errorhandler(500)
def internal_error(error):
    return jsonify({
        "error": True,
        "message": "Internal server error",
        "timestamp": datetime.now().isoformat()
    }), 500

# For local development
if __name__ == '__main__':
    app.run(debug=True)
