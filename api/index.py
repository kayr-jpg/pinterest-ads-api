#!/usr/bin/env python3
"""
Pinterest Ads API Server for Vercel - Production Ready v2.1
Based on Pinterest Ads API v5
Read-only implementation with comprehensive metrics support
Includes placement/interest/pin analytics
"""

import json
import os
import requests
import time
import logging
from datetime import datetime, timedelta
from functools import wraps
from flask import Flask, request, jsonify
from flask_cors import CORS

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Create Flask app
app = Flask(__name__)
CORS(app)  # Enable CORS for all routes

# Pinterest Ads API configuration from environment variables
PINTEREST_ACCESS_TOKEN = os.environ.get('PINTEREST_ACCESS_TOKEN')
PINTEREST_AD_ACCOUNT_ID = os.environ.get('PINTEREST_AD_ACCOUNT_ID')
PINTEREST_APP_ID = os.environ.get('PINTEREST_APP_ID')
PINTEREST_APP_SECRET = os.environ.get('PINTEREST_APP_SECRET')
PINTEREST_API_VERSION = "v5"
PINTEREST_BASE_URL = f"https://api.pinterest.com/{PINTEREST_API_VERSION}"

# Rate limiting configuration
CALLS_PER_MINUTE = 30
MIN_INTERVAL = 60.0 / CALLS_PER_MINUTE
last_api_call = [0.0]

# Pinterest API v5 Metric Names - Comprehensive list
PINTEREST_METRICS = {
    # Core Performance Metrics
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

    # Engagement Metrics
    "engagement": "TOTAL_ENGAGEMENT",
    "engagement_rate": "ENGAGEMENT_RATE",
    "saves": "REPIN_1",
    "save_rate": "REPIN_RATE",
    "pin_clicks": "PIN_CLICK",
    "outbound_clicks": "OUTBOUND_CLICK_1",
    "total_saves": "TOTAL_REPIN_RATE",

    # Conversion Metrics
    "conversions": "TOTAL_CONVERSIONS",
    "conversions_checkout": "TOTAL_CHECKOUT",
    "conversions_lead": "TOTAL_LEAD",
    "conversions_signup": "TOTAL_SIGNUP",
    "conversions_page_visit": "TOTAL_PAGE_VISIT",
    "conversions_add_to_cart": "TOTAL_ADD_TO_CART",
    "conversions_custom": "TOTAL_CUSTOM",

    # Cost Per Action Metrics
    "cost_per_conversion": "COST_PER_CONVERSION",
    "cost_per_lead": "COST_PER_LEAD",
    "cost_per_checkout": "WEB_CHECKOUT_COST_PER_ACTION",
    "cost_per_page_visit": "PAGE_VISIT_COST_PER_ACTION",

    # ROAS Metrics
    "roas": "CHECKOUT_ROAS",
    "roas_custom": "CUSTOM_ROAS",
    "roas_page_visit": "PAGE_VISIT_ROAS",

    # Video Metrics
    "video_views": "TOTAL_VIDEO_MRC_VIEWS",
    "video_starts": "TOTAL_VIDEO_P0_COMBINED",
    "video_25_complete": "TOTAL_VIDEO_P25_COMBINED",
    "video_50_complete": "TOTAL_VIDEO_P50_COMBINED",
    "video_75_complete": "TOTAL_VIDEO_P75_COMBINED",
    "video_95_complete": "TOTAL_VIDEO_P95_COMBINED",
    "video_100_complete": "TOTAL_VIDEO_P100_COMPLETE",
    "video_avg_watch_time": "TOTAL_VIDEO_AVG_WATCHTIME_IN_SECOND",
    "video_3sec_views": "TOTAL_VIDEO_3SEC_VIEWS",

    # Additional Metrics
    "frequency": "TOTAL_IMPRESSION_FREQUENCY",
    "reach": "TOTAL_IMPRESSION_USER",
    "web_sessions": "TOTAL_WEB_SESSIONS"
}

def rate_limit(func):
    """Decorator to rate limit API calls"""
    @wraps(func)
    def wrapper(*args, **kwargs):
        elapsed = time.time() - last_api_call[0]
        left_to_wait = MIN_INTERVAL - elapsed
        if left_to_wait > 0:
            logger.info(f"Rate limiting: waiting {left_to_wait:.2f} seconds")
            time.sleep(left_to_wait)

        result = func(*args, **kwargs)
        last_api_call[0] = time.time()
        return result
    return wrapper

@rate_limit
def make_pinterest_request(method: str, endpoint: str, params: dict = None, data: dict = None, max_retries=3):
    """Make authenticated request to Pinterest API with retry logic and rate limiting"""
    if not PINTEREST_ACCESS_TOKEN:
        raise Exception("PINTEREST_ACCESS_TOKEN environment variable not set")

    if params is None:
        params = {}

    # Build full URL
    url = f"{PINTEREST_BASE_URL}/{endpoint}"

    # Set up headers
    headers = {
        'Authorization': f'Bearer {PINTEREST_ACCESS_TOKEN}',
        'Content-Type': 'application/json'
    }

    for attempt in range(max_retries):
        try:
            logger.info(f"API Call Attempt {attempt + 1}: {method} {endpoint}")

            if method == "GET":
                response = requests.get(url, params=params, headers=headers, timeout=30)
            elif method == "POST":
                response = requests.post(url, json=data, headers=headers, timeout=30)
            elif method == "PATCH":
                response = requests.patch(url, json=data, headers=headers, timeout=30)
            elif method == "DELETE":
                response = requests.delete(url, headers=headers, timeout=30)

            # Log response status
            logger.info(f"API Response Status: {response.status_code}")

            # Handle different response codes
            if response.status_code == 200:
                return response.json()
            elif response.status_code == 201:
                return response.json()
            elif response.status_code == 204:
                return {"success": True, "message": "Operation completed successfully"}
            elif response.status_code == 429:  # Rate limit
                wait_time = min(2 ** attempt * 60, 300)
                logger.warning(f"Rate limited. Waiting {wait_time} seconds before retry")
                if attempt < max_retries - 1:
                    time.sleep(wait_time)
                    continue
                else:
                    raise Exception(f"Rate limit exceeded after {max_retries} attempts")
            elif response.status_code in [401, 403]:
                error_msg = response.json().get('message', 'Authentication failed')
                raise Exception(f"Authentication error: {error_msg}")
            else:
                response.raise_for_status()

        except requests.exceptions.HTTPError as e:
            error_response = response.json() if response.content else {}
            error_msg = error_response.get('message', str(e))
            logger.error(f"HTTP error {response.status_code}: {error_msg}")
            raise Exception(f"Pinterest API error ({response.status_code}): {error_msg}")

        except requests.exceptions.Timeout:
            wait_time = 30 * (attempt + 1)
            logger.warning(f"Request timeout. Waiting {wait_time} seconds before retry")
            if attempt < max_retries - 1:
                time.sleep(wait_time)
                continue
            else:
                raise Exception(f"Request timeout after {max_retries} attempts")

        except Exception as e:
            logger.error(f"Unexpected error: {str(e)}")
            if attempt < max_retries - 1:
                time.sleep(10)
                continue
            else:
                raise

def get_date_range(date_preset: str):
    """Convert date preset to actual date range for Pinterest"""
    today = datetime.now()

    if date_preset == "TODAY":
        start_date = end_date = today.strftime("%Y-%m-%d")
    elif date_preset == "YESTERDAY":
        yesterday = today - timedelta(days=1)
        start_date = end_date = yesterday.strftime("%Y-%m-%d")
    elif date_preset == "LAST_7_DAYS":
        start_date = (today - timedelta(days=7)).strftime("%Y-%m-%d")
        end_date = today.strftime("%Y-%m-%d")
    elif date_preset == "LAST_14_DAYS":
        start_date = (today - timedelta(days=14)).strftime("%Y-%m-%d")
        end_date = today.strftime("%Y-%m-%d")
    elif date_preset == "LAST_30_DAYS":
        start_date = (today - timedelta(days=30)).strftime("%Y-%m-%d")
        end_date = today.strftime("%Y-%m-%d")
    else:
        # Default to last 7 days
        start_date = (today - timedelta(days=7)).strftime("%Y-%m-%d")
        end_date = today.strftime("%Y-%m-%d")

    return start_date, end_date

def get_default_metrics(level="campaign"):
    """Get default metrics based on reporting level"""
    base_metrics = [
        "SPEND_IN_DOLLAR",
        "PAID_IMPRESSION",
        "CLICKTHROUGH_1",
        "CTR",
        "CPM_IN_DOLLAR",
        "ECPC_IN_DOLLAR",
        "TOTAL_ENGAGEMENT",
        "REPIN_1",
        "REPIN_RATE",
        "OUTBOUND_CLICK_1"
    ]

    conversion_metrics = [
        "TOTAL_CONVERSIONS",
        "TOTAL_CHECKOUT",
        "TOTAL_LEAD",
        "TOTAL_SIGNUP",
        "TOTAL_PAGE_VISIT",
        "COST_PER_LEAD"
    ]

    if level == "video":
        video_metrics = [
            "TOTAL_VIDEO_MRC_VIEWS",
            "TOTAL_VIDEO_P0_COMBINED",
            "TOTAL_VIDEO_P25_COMBINED",
            "TOTAL_VIDEO_P50_COMBINED",
            "TOTAL_VIDEO_P75_COMBINED",
            "TOTAL_VIDEO_P100_COMPLETE",
            "TOTAL_VIDEO_AVG_WATCHTIME_IN_SECOND"
        ]
        return base_metrics + video_metrics

    return base_metrics + conversion_metrics

def safe_api_response(func):
    """Decorator to safely handle API calls and return proper JSON responses"""
    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            error_msg = str(e)
            logger.error(f"API call failed in {func.__name__}: {error_msg}")

            # Return structured error response
            return jsonify({
                "error": True,
                "message": error_msg,
                "function": func.__name__,
                "timestamp": datetime.now().isoformat()
            }), 500
    return wrapper

# =============================================================================
# API ENDPOINTS
# =============================================================================

@app.route('/')
def health_check():
    """Health check endpoint"""
    return jsonify({
        "status": "Pinterest Ads API is running",
        "version": "2.2.0",  # Updated version
        "timestamp": datetime.now().isoformat(),
        "features": [
            "✅ Campaign, AdGroup, and Ad level analytics",
            "✅ Comprehensive conversion tracking",
            "✅ Video performance metrics",
            "✅ Placement insights (device targeting)",
            "✅ Interest analytics",
            "✅ Pin performance tracking",
            "✅ Keyword analytics",
            "✅ Custom audiences",
            "✅ Rate limiting and error handling",
            "✅ USD currency support",
            "✅ Custom date ranges (NEW)"  # Added this
        ],
        "endpoints": {
            "health": "/",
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
        "date_range_options": {
            "presets": ["TODAY", "YESTERDAY", "LAST_7_DAYS", "LAST_14_DAYS", "LAST_30_DAYS"],
            "custom": "Use start_date and end_date parameters (format: YYYY-MM-DD)"
        }
    })

@app.route('/test')
@safe_api_response
def test_connection():
    """Test connection to Pinterest Ads API and get account info"""
    try:
        # Test with user account endpoint
        user_response = make_pinterest_request("GET", "user_account")

        # Get ad account info
        ad_account_response = make_pinterest_request(
            "GET",
            f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}"
        )

        result = {
            "connection_status": "✅ Connected successfully",
            "user_info": {
                "username": user_response.get("username"),
                "account_type": user_response.get("account_type")
            },
            "ad_account_info": {
                "id": ad_account_response.get("id"),
                "name": ad_account_response.get("name"),
                "currency": ad_account_response.get("currency"),
                "country": ad_account_response.get("country"),
                "permissions": ad_account_response.get("permissions", [])
            },
            "api_version": PINTEREST_API_VERSION,
            "app_id": PINTEREST_APP_ID,
            "rate_limit_info": f"Rate limited to {CALLS_PER_MINUTE} calls/minute",
            "available_scopes": "ads:read (write operations require additional permissions)",
            "environment_check": {
                "PINTEREST_ACCESS_TOKEN": "✅ Set" if PINTEREST_ACCESS_TOKEN else "❌ Missing",
                "PINTEREST_AD_ACCOUNT_ID": "✅ Set" if PINTEREST_AD_ACCOUNT_ID else "❌ Missing",
                "PINTEREST_APP_ID": "✅ Set" if PINTEREST_APP_ID else "❌ Missing",
                "PINTEREST_APP_SECRET": "✅ Set" if PINTEREST_APP_SECRET else "❌ Missing"
            }
        }

        return jsonify(result)

    except Exception as e:
        return jsonify({"error": True, "message": f"Connection test failed: {str(e)}"}), 500

@app.route('/account')
@safe_api_response
def get_ad_account_info():
    """Get detailed ad account information including currency and permissions"""
    response = make_pinterest_request("GET", f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}")
    return jsonify(response)

@app.route('/campaigns')
@safe_api_response
def get_campaigns():
    """Get advertising campaigns from Pinterest Ads"""
    entity_statuses = request.args.get('entity_statuses', 'ACTIVE,PAUSED').split(',')
    limit = int(request.args.get('limit', 25))

    params = {
        "entity_statuses": ",".join(entity_statuses),
        "page_size": limit
    }

    response = make_pinterest_request(
        "GET",
        f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}/campaigns",
        params=params
    )

    campaigns = []
    for campaign in response.get("items", []):
        campaigns.append({
            "id": campaign.get("id"),
            "name": campaign.get("name"),
            "status": campaign.get("status"),
            "objective_type": campaign.get("objective_type"),
            "daily_spend_cap": campaign.get("daily_spend_cap"),
            "daily_spend_cap_formatted": f"${campaign.get('daily_spend_cap', 0) / 1000000:.2f}" if campaign.get('daily_spend_cap') else "No daily cap",
            "lifetime_spend_cap": campaign.get("lifetime_spend_cap"),
            "lifetime_spend_cap_formatted": f"${campaign.get('lifetime_spend_cap', 0) / 1000000:.2f}" if campaign.get('lifetime_spend_cap') else "No lifetime cap",
            "created_time": campaign.get("created_time"),
            "updated_time": campaign.get("updated_time")
        })

    result = {
        "total_campaigns": len(campaigns),
        "campaigns": campaigns
    }

    return jsonify(result)

@app.route('/campaigns/<campaign_id>/analytics')
@safe_api_response
def get_campaign_analytics(campaign_id):
    """Get performance metrics for a campaign"""
    # Check for custom dates first
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')

    # If no custom dates provided, fall back to date_preset
    if not start_date or not end_date:
        date_preset = request.args.get('date_preset', 'LAST_7_DAYS')
        start_date, end_date = get_date_range(date_preset)

    granularity = request.args.get('granularity', 'DAY')

    # Use provided metrics or defaults
    metrics_param = request.args.get('metrics')
    if metrics_param:
        metrics = metrics_param.split(',')
    else:
        metrics = get_default_metrics("campaign")

    params = {
        "start_date": start_date,
        "end_date": end_date,
        "columns": ",".join(metrics),
        "granularity": granularity
    }

    response = make_pinterest_request(
        "GET",
        f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}/campaigns/analytics",
        params={**params, "campaign_ids": campaign_id}
    )

    # Calculate summary
    summary = {
        "campaign_id": campaign_id,
        "date_range": f"{start_date} to {end_date}",
        "granularity": granularity,
        "daily_data": response,
        "totals": {},
        "averages": {}
    }

    # Aggregate totals and calculate averages
    if response:
        for metric in metrics:
            values = [float(day.get(metric, 0)) for day in response if day.get(metric) is not None]
            if values:
                summary["totals"][metric] = sum(values)
                summary["averages"][metric] = sum(values) / len(values)

        # Add formatted currency values for spend metrics
        if "SPEND_IN_DOLLAR" in summary["totals"]:
            summary["totals"]["SPEND_IN_DOLLAR_FORMATTED"] = f"${summary['totals']['SPEND_IN_DOLLAR']:.2f}"

        # Calculate additional metrics
        if "CLICKTHROUGH_1" in summary["totals"] and "PAID_IMPRESSION" in summary["totals"]:
            if summary["totals"]["PAID_IMPRESSION"] > 0:
                summary["calculated_ctr"] = (summary["totals"]["CLICKTHROUGH_1"] / summary["totals"]["PAID_IMPRESSION"]) * 100

    return jsonify(summary)

@app.route('/campaigns/<campaign_id>/ad-groups')
@safe_api_response
def get_ad_groups(campaign_id):
    """Get ad groups for a campaign"""
    entity_statuses = request.args.get('entity_statuses', 'ACTIVE,PAUSED').split(',')
    limit = int(request.args.get('limit', 50))

    params = {
        "campaign_ids": campaign_id,
        "entity_statuses": ",".join(entity_statuses),
        "page_size": limit
    }

    response = make_pinterest_request(
        "GET",
        f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}/ad_groups",
        params=params
    )

    ad_groups = []
    for ad_group in response.get("items", []):
        ad_groups.append({
            "id": ad_group.get("id"),
            "name": ad_group.get("name"),
            "status": ad_group.get("status"),
            "campaign_id": ad_group.get("campaign_id"),
            "budget_in_micro_currency": ad_group.get("budget_in_micro_currency"),
            "budget_formatted": f"${ad_group.get('budget_in_micro_currency', 0) / 1000000:.2f}" if ad_group.get('budget_in_micro_currency') else "No budget",
            "bid_in_micro_currency": ad_group.get("bid_in_micro_currency"),
            "bid_formatted": f"${ad_group.get('bid_in_micro_currency', 0) / 1000000:.2f}" if ad_group.get('bid_in_micro_currency') else "Auto-bid",
            "optimization_goal_metadata": ad_group.get("optimization_goal_metadata"),
            "targeting_spec": ad_group.get("targeting_spec"),
            "created_time": ad_group.get("created_time"),
            "updated_time": ad_group.get("updated_time")
        })

    result = {
        "campaign_id": campaign_id,
        "total_ad_groups": len(ad_groups),
        "ad_groups": ad_groups
    }

    return jsonify(result)

@app.route('/ad-groups/<ad_group_id>/analytics')
@safe_api_response
def get_ad_group_analytics(ad_group_id):
    """Get performance metrics for an ad group"""
    # Check for custom dates first
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')

    # If no custom dates provided, fall back to date_preset
    if not start_date or not end_date:
        date_preset = request.args.get('date_preset', 'LAST_7_DAYS')
        start_date, end_date = get_date_range(date_preset)

    granularity = request.args.get('granularity', 'DAY')

    # Use provided metrics or defaults
    metrics_param = request.args.get('metrics')
    if metrics_param:
        metrics = metrics_param.split(',')
    else:
        metrics = get_default_metrics("ad_group")

    params = {
        "start_date": start_date,
        "end_date": end_date,
        "columns": ",".join(metrics),
        "granularity": granularity,
        "ad_group_ids": ad_group_id
    }

    response = make_pinterest_request(
        "GET",
        f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}/ad_groups/analytics",
        params=params
    )

    # Calculate summary
    summary = {
        "ad_group_id": ad_group_id,
        "date_range": f"{start_date} to {end_date}",
        "granularity": granularity,
        "analytics": response,
        "totals": {},
        "averages": {}
    }

    # Aggregate metrics
    if response:
        for metric in metrics:
            values = [float(day.get(metric, 0)) for day in response if day.get(metric) is not None]
            if values:
                summary["totals"][metric] = sum(values)
                summary["averages"][metric] = sum(values) / len(values)

    return jsonify(summary)

@app.route('/ad-groups/<ad_group_id>/ads')
@safe_api_response
def get_ads(ad_group_id):
    """Get ads for an ad group"""
    entity_statuses = request.args.get('entity_statuses', 'ACTIVE,PAUSED').split(',')
    limit = int(request.args.get('limit', 50))

    params = {
        "ad_group_ids": ad_group_id,
        "entity_statuses": ",".join(entity_statuses),
        "page_size": limit
    }

    response = make_pinterest_request(
        "GET",
        f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}/ads",
        params=params
    )

    ads = []
    for ad in response.get("items", []):
        ads.append({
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
        })

    result = {
        "ad_group_id": ad_group_id,
        "total_ads": len(ads),
        "ads": ads,
        "creative_type_breakdown": {}
    }

    # Add creative type breakdown
    for ad in ads:
        creative_type = ad.get("creative_type", "Unknown")
        result["creative_type_breakdown"][creative_type] = result["creative_type_breakdown"].get(creative_type, 0) + 1

    return jsonify(result)

@app.route('/ads/<ad_id>/analytics')
@safe_api_response
def get_ad_analytics(ad_id):
    """Get performance metrics for an individual ad"""
    # Check for custom dates first
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')

    # If no custom dates provided, fall back to date_preset
    if not start_date or not end_date:
        date_preset = request.args.get('date_preset', 'LAST_7_DAYS')
        start_date, end_date = get_date_range(date_preset)

    granularity = request.args.get('granularity', 'DAY')

    # Use provided metrics or defaults
    metrics_param = request.args.get('metrics')
    if metrics_param:
        metrics = metrics_param.split(',')
    else:
        metrics = get_default_metrics("ad")

    params = {
        "start_date": start_date,
        "end_date": end_date,
        "columns": ",".join(metrics),
        "granularity": granularity,
        "ad_ids": ad_id
    }

    response = make_pinterest_request(
        "GET",
        f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}/ads/analytics",
        params=params
    )

    # Calculate summary
    summary = {
        "ad_id": ad_id,
        "date_range": f"{start_date} to {end_date}",
        "granularity": granularity,
        "analytics": response,
        "totals": {},
        "averages": {}
    }

    # Aggregate metrics
    if response:
        for metric in metrics:
            values = [float(day.get(metric, 0)) for day in response if day.get(metric) is not None]
            if values:
                summary["totals"][metric] = sum(values)
                summary["averages"][metric] = sum(values) / len(values)

    return jsonify(summary)

@app.route('/account/analytics')
@safe_api_response
def get_account_analytics():
    """Get account-level performance analytics"""
    # Check for custom dates first
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')

    # If no custom dates provided, fall back to date_preset
    if not start_date or not end_date:
        date_preset = request.args.get('date_preset', 'LAST_7_DAYS')
        start_date, end_date = get_date_range(date_preset)

    granularity = request.args.get('granularity', 'DAY')

    # Use provided metrics or defaults
    metrics_param = request.args.get('metrics')
    if metrics_param:
        metrics = metrics_param.split(',')
    else:
        metrics = get_default_metrics("account")

    params = {
        "start_date": start_date,
        "end_date": end_date,
        "columns": ",".join(metrics),
        "granularity": granularity
    }

    response = make_pinterest_request(
        "GET",
        f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}/analytics",
        params=params
    )

    # Calculate totals
    summary = {
        "date_range": f"{start_date} to {end_date}",
        "granularity": granularity,
        "daily_data": response,
        "totals": {},
        "averages": {}
    }

    if response:
        for metric in metrics:
            values = [float(day.get(metric, 0)) for day in response if day.get(metric) is not None]
            if values:
                summary["totals"][metric] = sum(values)
                summary["averages"][metric] = sum(values) / len(values)

        # Add formatted values
        if "SPEND_IN_DOLLAR" in summary["totals"]:
            summary["totals"]["SPEND_IN_DOLLAR_FORMATTED"] = f"${summary['totals']['SPEND_IN_DOLLAR']:.2f}"
            summary["averages"]["SPEND_IN_DOLLAR_FORMATTED"] = f"${summary['averages']['SPEND_IN_DOLLAR']:.2f}"

    return jsonify(summary)

@app.route('/campaigns/<campaign_id>/video-analytics')
@safe_api_response
def get_video_analytics(campaign_id):
    """Get detailed video performance metrics for campaigns with video ads"""
    # Check for custom dates first
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')

    # If no custom dates provided, fall back to date_preset
    if not start_date or not end_date:
        date_preset = request.args.get('date_preset', 'LAST_7_DAYS')
        start_date, end_date = get_date_range(date_preset)

    # Video-specific metrics
    video_metrics = get_default_metrics("video")

    params = {
        "start_date": start_date,
        "end_date": end_date,
        "columns": ",".join(video_metrics),
        "granularity": "DAY",
        "campaign_ids": campaign_id
    }

    response = make_pinterest_request(
        "GET",
        f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}/campaigns/analytics",
        params=params
    )

    # Calculate video performance summary
    summary = {
        "campaign_id": campaign_id,
        "date_range": f"{start_date} to {end_date}",
        "video_analytics": response,
        "video_performance_summary": {},
        "completion_funnel": {}
    }

    if response:
        # Calculate totals
        total_starts = sum(float(day.get("TOTAL_VIDEO_P0_COMBINED", 0)) for day in response)
        total_25 = sum(float(day.get("TOTAL_VIDEO_P25_COMBINED", 0)) for day in response)
        total_50 = sum(float(day.get("TOTAL_VIDEO_P50_COMBINED", 0)) for day in response)
        total_75 = sum(float(day.get("TOTAL_VIDEO_P75_COMBINED", 0)) for day in response)
        total_95 = sum(float(day.get("TOTAL_VIDEO_P95_COMBINED", 0)) for day in response)
        total_100 = sum(float(day.get("TOTAL_VIDEO_P100_COMPLETE", 0)) for day in response)

        summary["video_performance_summary"] = {
            "total_video_starts": int(total_starts),
            "total_video_views": sum(float(day.get("TOTAL_VIDEO_MRC_VIEWS", 0)) for day in response),
            "average_watch_time_seconds": sum(float(day.get("TOTAL_VIDEO_AVG_WATCHTIME_IN_SECOND", 0)) for day in response) / len(response) if response else 0,
            "total_spend": sum(float(day.get("SPEND_IN_DOLLAR", 0)) for day in response)
        }

        # Calculate completion rates
        if total_starts > 0:
            summary["completion_funnel"] = {
                "25_percent": {"count": int(total_25), "rate": f"{(total_25 / total_starts * 100):.2f}%"},
                "50_percent": {"count": int(total_50), "rate": f"{(total_50 / total_starts * 100):.2f}%"},
                "75_percent": {"count": int(total_75), "rate": f"{(total_75 / total_starts * 100):.2f}%"},
                "95_percent": {"count": int(total_95), "rate": f"{(total_95 / total_starts * 100):.2f}%"},
                "100_percent": {"count": int(total_100), "rate": f"{(total_100 / total_starts * 100):.2f}%"}
            }

    return jsonify(summary)

@@app.route('/campaigns/<campaign_id>/placement-insights')
@safe_api_response
def get_placement_insights(campaign_id):
    """Get performance breakdown by placement (device type and platform)"""
    # Check for custom dates first
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')

    # If no custom dates provided, fall back to date_preset
    if not start_date or not end_date:
        date_preset = request.args.get('date_preset', 'LAST_7_DAYS')
        start_date, end_date = get_date_range(date_preset)

    # Get analytics by device type - using ad group level for more detail
    metrics = [
        "SPEND_IN_DOLLAR",
        "PAID_IMPRESSION",
        "CLICKTHROUGH_1",
        "CTR",
        "CPM_IN_DOLLAR",
        "ECPC_IN_DOLLAR",
        "TOTAL_CONVERSIONS",
        "REPIN_1"
    ]

    # Get campaign ad groups first
    ad_groups_params = {
        "campaign_ids": campaign_id,
        "entity_statuses": "ACTIVE,PAUSED",
        "page_size": 100
    }

    ad_groups_response = make_pinterest_request(
        "GET",
        f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}/ad_groups",
        params=ad_groups_params
    )

    # Analyze targeting specs to understand device placement
    device_breakdown = {
        "all_devices": {"ad_groups": [], "metrics": {}},
        "mobile": {"ad_groups": [], "metrics": {}},
        "desktop": {"ad_groups": [], "metrics": {}},
        "tablet": {"ad_groups": [], "metrics": {}}
    }

    for ad_group in ad_groups_response.get("items", []):
        targeting_spec = ad_group.get("targeting_spec", {})
        app_types = targeting_spec.get("APPTYPE", [])

        # Categorize by device type
        if "web" in app_types and any(mobile in app_types for mobile in ["web_mobile", "iphone", "android_mobile"]):
            device_breakdown["all_devices"]["ad_groups"].append(ad_group.get("id"))
        elif "web" in app_types:
            device_breakdown["desktop"]["ad_groups"].append(ad_group.get("id"))
        elif any(mobile in app_types for mobile in ["web_mobile", "iphone", "android_mobile"]):
            device_breakdown["mobile"]["ad_groups"].append(ad_group.get("id"))
        elif any(tablet in app_types for tablet in ["ipad", "android_tablet"]):
            device_breakdown["tablet"]["ad_groups"].append(ad_group.get("id"))

    # Get analytics for each device category
    params = {
        "start_date": start_date,
        "end_date": end_date,
        "columns": ",".join(metrics),
        "granularity": "TOTAL"
    }

    response = make_pinterest_request(
        "GET",
        f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}/campaigns/analytics",
        params={**params, "campaign_ids": campaign_id}
    )

    # Create placement insights summary
    result = {
        "campaign_id": campaign_id,
        "date_range": f"{start_date} to {end_date}",
        "placement_breakdown": {
            "targeting_analysis": {
                "all_devices_ad_groups": len(device_breakdown["all_devices"]["ad_groups"]),
                "mobile_only_ad_groups": len(device_breakdown["mobile"]["ad_groups"]),
                "desktop_only_ad_groups": len(device_breakdown["desktop"]["ad_groups"]),
                "tablet_only_ad_groups": len(device_breakdown["tablet"]["ad_groups"])
            },
            "campaign_totals": response[0] if response else {},
            "insights": []
        }
    }

    # Generate insights
    if response and response[0]:
        total_data = response[0]
        result["placement_breakdown"]["insights"] = [
            f"Campaign spending ${total_data.get('SPEND_IN_DOLLAR', 0):.2f} across all placements",
            f"Average CTR: {total_data.get('CTR', 0):.2f}%",
            f"Most ad groups ({len(device_breakdown['all_devices']['ad_groups'])}) target all device types",
            "Consider device-specific optimization for better performance"
        ]

    return jsonify(result)

@app.route('/campaigns/<campaign_id>/interest-analytics')
@safe_api_response
def get_interest_analytics(campaign_id):
    """Get performance analytics by interest targeting"""
    # Check for custom dates first
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')

    # If no custom dates provided, fall back to date_preset
    if not start_date or not end_date:
        date_preset = request.args.get('date_preset', 'LAST_7_DAYS')
        start_date, end_date = get_date_range(date_preset)

    # First get ad groups to analyze interest targeting
    ad_groups_params = {
        "campaign_ids": campaign_id,
        "entity_statuses": "ACTIVE,PAUSED",
        "page_size": 100
    }

    ad_groups_response = make_pinterest_request(
        "GET",
        f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}/ad_groups",
        params=ad_groups_params
    )

    # Analyze interest targeting
    interest_breakdown = {}
    ad_group_to_interests = {}

    for ad_group in ad_groups_response.get("items", []):
        ad_group_id = ad_group.get("id")
        targeting_spec = ad_group.get("targeting_spec", {})
        interests = targeting_spec.get("INTEREST", [])

        ad_group_to_interests[ad_group_id] = interests

        for interest_id in interests:
            if interest_id not in interest_breakdown:
                interest_breakdown[interest_id] = {
                    "ad_groups": [],
                    "metrics": {}
                }
            interest_breakdown[interest_id]["ad_groups"].append(ad_group_id)

    # Get analytics for each ad group
    if ad_group_to_interests:
        metrics = [
            "SPEND_IN_DOLLAR",
            "PAID_IMPRESSION",
            "CLICKTHROUGH_1",
            "CTR",
            "CPM_IN_DOLLAR",
            "ECPC_IN_DOLLAR",
            "TOTAL_CONVERSIONS",
            "REPIN_1",
            "REPIN_RATE"
        ]

        params = {
            "start_date": start_date,
            "end_date": end_date,
            "columns": ",".join(metrics),
            "granularity": "TOTAL",
            "ad_group_ids": ",".join(ad_group_to_interests.keys())
        }

        response = make_pinterest_request(
            "GET",
            f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}/ad_groups/analytics",
            params=params
        )

        # Aggregate metrics by interest
        for data in response:
            ad_group_id = data.get("AD_GROUP_ID")
            if ad_group_id in ad_group_to_interests:
                for interest_id in ad_group_to_interests[ad_group_id]:
                    for metric in metrics:
                        if metric not in interest_breakdown[interest_id]["metrics"]:
                            interest_breakdown[interest_id]["metrics"][metric] = 0
                        interest_breakdown[interest_id]["metrics"][metric] += float(data.get(metric, 0))

    # Calculate performance by interest
    interest_performance = []
    for interest_id, data in interest_breakdown.items():
        metrics = data["metrics"]
        if metrics.get("PAID_IMPRESSION", 0) > 0:
            performance = {
                "interest_id": interest_id,
                "ad_groups_count": len(data["ad_groups"]),
                "spend": f"${metrics.get('SPEND_IN_DOLLAR', 0):.2f}",
                "impressions": int(metrics.get("PAID_IMPRESSION", 0)),
                "clicks": int(metrics.get("CLICKTHROUGH_1", 0)),
                "ctr": f"{metrics.get('CTR', 0):.2f}%",
                "conversions": int(metrics.get("TOTAL_CONVERSIONS", 0)),
                "save_rate": f"{metrics.get('REPIN_RATE', 0):.2f}%"
            }
            interest_performance.append(performance)

    # Sort by spend
    interest_performance.sort(key=lambda x: float(x["spend"].replace("$", "")), reverse=True)

    result = {
        "campaign_id": campaign_id,
        "date_range": f"{start_date} to {end_date}",
        "interest_analytics": {
            "total_interests_targeted": len(interest_breakdown),
            "performance_by_interest": interest_performance[:10],  # Top 10 interests
            "insights": []
        }
    }

    # Generate insights
    if interest_performance:
        best_ctr_interest = max(interest_performance, key=lambda x: float(x["ctr"].replace("%", "")))
        result["interest_analytics"]["insights"] = [
            f"Campaign targets {len(interest_breakdown)} different interest segments",
            f"Best performing interest (CTR): {best_ctr_interest['interest_id']} with {best_ctr_interest['ctr']} CTR",
            "Consider expanding successful interest segments with higher budgets"
        ]

    return jsonify(result)

@app.route('/pin-performance')
@safe_api_response
def get_pin_performance():
    """Get detailed performance metrics for individual pins across campaigns"""
    campaign_id = request.args.get('campaign_id')
    ad_group_id = request.args.get('ad_group_id')
    limit = int(request.args.get('limit', 20))

    # Check for custom dates first
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')

    # If no custom dates provided, fall back to date_preset
    if not start_date or not end_date:
        date_preset = request.args.get('date_preset', 'LAST_7_DAYS')
        start_date, end_date = get_date_range(date_preset)

    # Get ads to find pins
    if ad_group_id:
        ads_params = {
            "ad_group_ids": ad_group_id,
            "entity_statuses": "ACTIVE,PAUSED",
            "page_size": limit
        }
    elif campaign_id:
        # First get ad groups for the campaign
        ad_groups_params = {
            "campaign_ids": campaign_id,
            "entity_statuses": "ACTIVE,PAUSED",
            "page_size": 100
        }
        ad_groups_response = make_pinterest_request(
            "GET",
            f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}/ad_groups",
            params=ad_groups_params
        )
        ad_group_ids = [ag.get("id") for ag in ad_groups_response.get("items", [])]

        if not ad_group_ids:
            return jsonify({
                "error": "No ad groups found for the specified campaign"
            })

        ads_params = {
            "ad_group_ids": ",".join(ad_group_ids[:10]),  # Limit to first 10 ad groups
            "entity_statuses": "ACTIVE,PAUSED",
            "page_size": limit
        }
    else:
        # Get account-wide top pins
        ads_params = {
            "entity_statuses": "ACTIVE",
            "page_size": limit
        }

    ads_response = make_pinterest_request(
        "GET",
        f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}/ads",
        params=ads_params
    )

    # Get analytics for each pin
    pin_performance = []

    for ad in ads_response.get("items", []):
        ad_id = ad.get("id")
        pin_id = ad.get("pin_id")

        if not pin_id:
            continue

        # Get analytics for this ad
        metrics = [
            "SPEND_IN_DOLLAR",
            "PAID_IMPRESSION",
            "CLICKTHROUGH_1",
            "CTR",
            "REPIN_1",
            "REPIN_RATE",
            "TOTAL_ENGAGEMENT",
            "TOTAL_CONVERSIONS",
            "ECPC_IN_DOLLAR"
        ]

        params = {
            "start_date": start_date,
            "end_date": end_date,
            "columns": ",".join(metrics),
            "granularity": "TOTAL",
            "ad_ids": ad_id
        }

        analytics_response = make_pinterest_request(
            "GET",
            f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}/ads/analytics",
            params=params
        )

        if analytics_response and analytics_response[0]:
            data = analytics_response[0]
            pin_data = {
                "pin_id": pin_id,
                "ad_id": ad_id,
                "ad_name": ad.get("name"),
                "creative_type": ad.get("creative_type"),
                "status": ad.get("status"),
                "metrics": {
                    "spend": f"${data.get('SPEND_IN_DOLLAR', 0):.2f}",
                    "impressions": int(data.get("PAID_IMPRESSION", 0)),
                    "clicks": int(data.get("CLICKTHROUGH_1", 0)),
                    "ctr": f"{data.get('CTR', 0):.3f}%",
                    "saves": int(data.get("REPIN_1", 0)),
                    "save_rate": f"{data.get('REPIN_RATE', 0):.2f}%",
                    "pin_clicks": int(data.get("PIN_CLICK", 0)),
                    "engagement": int(data.get("TOTAL_ENGAGEMENT", 0)),
                    "conversions": int(data.get("TOTAL_CONVERSIONS", 0)),
                    "cpc": f"${data.get('ECPC_IN_DOLLAR', 0):.2f}"
                }
            }
            pin_performance.append(pin_data)

    # Sort by spend
    pin_performance.sort(key=lambda x: float(x["metrics"]["spend"].replace("$", "")), reverse=True)

    # Calculate totals
    total_spend = sum(float(p["metrics"]["spend"].replace("$", "")) for p in pin_performance)
    total_impressions = sum(p["metrics"]["impressions"] for p in pin_performance)
    total_clicks = sum(p["metrics"]["clicks"] for p in pin_performance)
    total_saves = sum(p["metrics"]["saves"] for p in pin_performance)

    result = {
        "date_range": f"{start_date} to {end_date}",
        "filters": {
            "campaign_id": campaign_id,
            "ad_group_id": ad_group_id
        },
        "pin_performance_summary": {
            "total_pins_analyzed": len(pin_performance),
            "total_spend": f"${total_spend:.2f}",
            "total_impressions": f"{total_impressions:,}",
            "total_clicks": f"{total_clicks:,}",
            "total_saves": f"{total_saves:,}",
            "average_ctr": f"{(total_clicks / total_impressions * 100):.2f}%" if total_impressions > 0 else "0%"
        },
        "top_performing_pins": pin_performance[:limit],
        "insights": []
    }

    # Generate insights
    if pin_performance:
        # Find best performing pins
        best_ctr_pin = max(pin_performance, key=lambda x: float(x["metrics"]["ctr"].replace("%", "")))
        best_save_rate_pin = max(pin_performance, key=lambda x: float(x["metrics"]["save_rate"].replace("%", "")))

        result["insights"] = [
            f"Best CTR: {best_ctr_pin['ad_name']} with {best_ctr_pin['metrics']['ctr']} CTR",
            f"Best save rate: {best_save_rate_pin['ad_name']} with {best_save_rate_pin['metrics']['save_rate']} save rate",
            f"Video pins: {len([p for p in pin_performance if p['creative_type'] == 'VIDEO'])} out of {len(pin_performance)}",
            "Consider creating more variations of top-performing pins"
        ]

    return jsonify(result)

@app.route('/audiences')
@safe_api_response
def get_audiences():
    """Get custom audiences for targeting"""
    limit = int(request.args.get('limit', 25))

    params = {
        "page_size": limit
    }

    response = make_pinterest_request(
        "GET",
        f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}/audiences",
        params=params
    )

    audiences = []
    for audience in response.get("items", []):
        audiences.append({
            "id": audience.get("id"),
            "name": audience.get("name"),
            "audience_type": audience.get("audience_type"),
            "size": audience.get("size"),
            "status": audience.get("status"),
            "type": audience.get("type"),
            "created_time": audience.get("created_timestamp"),
            "updated_time": audience.get("updated_time")
        })

    result = {
        "total_audiences": len(audiences),
        "audiences": audiences
    }

    return jsonify(result)

@app.route('/ad-groups/<ad_group_id>/keywords')
@safe_api_response
def get_keywords(ad_group_id):
    """Get keyword performance for an ad group"""
    limit = int(request.args.get('limit', 100))

    params = {
        "ad_group_id": ad_group_id,
        "page_size": limit
    }

    response = make_pinterest_request(
        "GET",
        f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}/keywords",
        params=params
    )

    keywords = []
    for keyword in response.get("items", []):
        keywords.append({
            "id": keyword.get("id"),
            "value": keyword.get("value"),
            "match_type": keyword.get("match_type"),
            "bid": keyword.get("bid"),
            "bid_formatted": f"${keyword.get('bid', 0) / 1000000:.2f}" if keyword.get('bid') else "Auto-bid"
        })

    result = {
        "ad_group_id": ad_group_id,
        "total_keywords": len(keywords),
        "keywords": keywords
    }

    return jsonify(result)

@app.route('/conversion-tags')
@safe_api_response
def get_conversion_tags():
    """Get conversion tracking tags for the ad account"""
    response = make_pinterest_request(
        "GET",
        f"ad_accounts/{PINTEREST_AD_ACCOUNT_ID}/conversion_tags"
    )

    tags = []
    for tag in response.get("items", []):
        tags.append({
            "id": tag.get("id"),
            "name": tag.get("name"),
            "status": tag.get("status"),
            "version": tag.get("version"),
            "configs": tag.get("configs"),
            "last_fired_time": tag.get("last_fired_time_ms")
        })

    result = {
        "total_tags": len(tags),
        "conversion_tags": tags
    }

    return jsonify(result)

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
