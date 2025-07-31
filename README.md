# Pinterest Ads API for Vercel

A Flask-based REST API wrapper for Pinterest Ads API v5, designed for deployment on Vercel. This API provides comprehensive analytics and management capabilities for Pinterest advertising campaigns.

## Features

- ✅ Campaign, AdGroup, and Ad level analytics
- ✅ Comprehensive conversion tracking
- ✅ Video performance metrics
- ✅ Placement insights (device targeting)
- ✅ Interest analytics
- ✅ Pin performance tracking
- ✅ Keyword analytics
- ✅ Custom audiences
- ✅ Rate limiting and error handling
- ✅ USD currency support

## Setup

1. Clone this repository
2. Set up environment variables in Vercel
3. Deploy to Vercel

## Environment Variables

Required environment variables:
- `PINTEREST_ACCESS_TOKEN`
- `PINTEREST_AD_ACCOUNT_ID`
- `PINTEREST_APP_ID`
- `PINTEREST_APP_SECRET`

## API Endpoints

### Health Check
- `GET /` - Health check and feature list

### Connection
- `GET /test` - Test API connection

### Account
- `GET /account` - Get ad account information
- `GET /account/analytics` - Get account-level analytics

### Campaigns
- `GET /campaigns` - List campaigns
- `GET /campaigns/<campaign_id>/analytics` - Get campaign analytics
- `GET /campaigns/<campaign_id>/ad-groups` - List ad groups in campaign
- `GET /campaigns/<campaign_id>/video-analytics` - Get video metrics
- `GET /campaigns/<campaign_id>/placement-insights` - Get placement breakdown
- `GET /campaigns/<campaign_id>/interest-analytics` - Get interest targeting analytics

### Ad Groups
- `GET /ad-groups/<ad_group_id>/analytics` - Get ad group analytics
- `GET /ad-groups/<ad_group_id>/ads` - List ads in ad group
- `GET /ad-groups/<ad_group_id>/keywords` - Get keywords

### Ads
- `GET /ads/<ad_id>/analytics` - Get ad analytics

### Other
- `GET /audiences` - List custom audiences
- `GET /conversion-tags` - List conversion tags
- `GET /pin-performance` - Get pin performance metrics

## Query Parameters

Most analytics endpoints support:
- `date_preset` - Date range (TODAY, YESTERDAY, LAST_7_DAYS, LAST_14_DAYS, LAST_30_DAYS)
- `granularity` - Time granularity (TOTAL, DAY, HOUR, WEEKLY, MONTHLY)
- `metrics` - Comma-separated list of metrics to retrieve

## Local Development

```bash
pip install -r requirements.txt
python api/index.py
