try:
    import httpx
except ImportError:
    httpx = None
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional


def to_unit_aware_quintal_price(modal_price: float, price_unit: str) -> Optional[float]:
    """
    Converts commodity prices to per-quintal standard only when unit is mass-based.
    Returns None when unit is piece, count, or volume (litre), avoiding corrupted conversions.
    """
    u = (price_unit or "").strip().lower()
    if u in ("quintal", "qtl", "100kg"):
        return round(float(modal_price), 2)
    if u in ("kg", "kilogram"):
        return round(float(modal_price) * 100.0, 2)
    if u in ("tonne", "ton", "metric ton"):
        return round(float(modal_price) / 10.0, 2)
    return None

class DataFetcherService:
    """Service to fetch real-time and historical data from official APIs."""

    def __init__(self):
        self.forecast_url = "https://api.open-meteo.com/v1/forecast"

    def fetch_climate_baseline(self, latitude: float, longitude: float) -> Dict[str, Any]:
        """Fetch real-time climate conditions and a seven-day forecast."""
        params = {
            "latitude": latitude,
            "longitude": longitude,
            "current": "temperature_2m,apparent_temperature,is_day,relative_humidity_2m,wind_speed_10m,precipitation,weather_code",
            "hourly": "soil_moisture_0_to_1cm",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max,weather_code,precipitation_probability_max",
            "timezone": "auto",
            "forecast_days": 7,
        }
        
        headers = {
            "User-Agent": "AgryKey-Agriculture/1.0 (https://agrykey.in; support@agrykey.in)",
            "Accept": "application/json",
        }
        
        data = None
        if httpx is not None:
            try:
                with httpx.Client(timeout=10.0, headers=headers) as client:
                    resp = client.get(self.forecast_url, params=params)
                    resp.raise_for_status()
                    data = resp.json()
            except Exception as e:
                print(f"[DataFetcher] httpx weather request failed: {e}. Trying urllib fallback...")

        if data is None:
            try:
                import urllib.parse
                import urllib.request
                import json
                qs = urllib.parse.urlencode(params)
                req = urllib.request.Request(
                    f"{self.forecast_url}?{qs}",
                    headers=headers,
                )
                with urllib.request.urlopen(req, timeout=10) as response:
                    if response.getcode() == 200:
                        data = json.loads(response.read().decode("utf-8"))
            except Exception as ur_err:
                print(f"[DataFetcher] urllib weather request failed: {ur_err}")

        if data and "current" in data:
            current_raw = data.get("current", {})
            daily_raw = data.get("daily", {})

            curr_temp = current_raw.get("temperature_2m")
            curr_hum = current_raw.get("relative_humidity_2m")
            if curr_temp is None or curr_hum is None:
                # Fails closed if critical observational fields are missing
                return {
                    "status": "unavailable",
                    "message": "Live meteorological fields are incomplete or invalid.",
                    "is_live": False,
                    "current": None,
                    "forecast": [],
                    "alerts": [],
                    "avg_max_temperature_c": None,
                    "total_precipitation_mm": None,
                    "climate_condition": "Unknown",
                }

            daily_max = daily_raw.get("temperature_2m_max", [])
            daily_min = daily_raw.get("temperature_2m_min", [])
            daily_precip = daily_raw.get("precipitation_sum", [])
            daily_wind = daily_raw.get("wind_speed_10m_max", [])
            daily_code = daily_raw.get("weather_code", [])
            daily_prob = daily_raw.get("precipitation_probability_max", [])
            daily_time = daily_raw.get("time", [])

            forecast = []
            for i in range(len(daily_time)):
                forecast.append(
                    {
                        "date": daily_time[i],
                        "temperature_max_c": round(float(daily_max[i]), 1) if (i < len(daily_max) and daily_max[i] is not None) else None,
                        "temperature_min_c": round(float(daily_min[i]), 1) if (i < len(daily_min) and daily_min[i] is not None) else None,
                        "precipitation_mm": round(float(daily_precip[i]), 1) if (i < len(daily_precip) and daily_precip[i] is not None) else None,
                        "precipitation_probability_percent": int(daily_prob[i]) if (i < len(daily_prob) and daily_prob[i] is not None) else None,
                        "wind_speed_max_kmh": round(float(daily_wind[i]), 1) if (i < len(daily_wind) and daily_wind[i] is not None) else None,
                        "weather_code": int(daily_code[i]) if (i < len(daily_code) and daily_code[i] is not None) else None,
                    }
                )

            valid_max = [float(x) for x in daily_max if x is not None]
            valid_precip = [float(x) for x in daily_precip if x is not None]
            avg_max_temp = float(sum(valid_max) / len(valid_max)) if valid_max else None
            total_rainfall = float(sum(valid_precip)) if valid_precip else None

            raw_wind = current_raw.get("wind_speed_10m")
            raw_precip = current_raw.get("precipitation")
            raw_code = current_raw.get("weather_code")
            current_conditions = {
                "apparent_temperature": current_raw.get("apparent_temperature"),
                "is_day": current_raw.get("is_day"),
                "temperature_c": round(float(curr_temp), 1),
                "humidity_percent": int(curr_hum),
                "wind_speed_kmh": round(float(raw_wind), 1) if raw_wind is not None else None,
                "precipitation_mm": round(float(raw_precip), 1) if raw_precip is not None else None,
                "weather_code": int(raw_code) if raw_code is not None else None,
            }
            hourly_raw = data.get("hourly", {})
            hourly_times = hourly_raw.get("time", [])
            hourly_moisture = hourly_raw.get("soil_moisture_0_to_1cm", [])
            current_time = current_raw.get("time")
            moisture = None
            hour = current_time[:13] + ":00" if current_time else None
            if hour and hour in hourly_times:
                moisture_index = hourly_times.index(hour)
                if moisture_index < len(hourly_moisture):
                    moisture = hourly_moisture[moisture_index]
            current_conditions["soil_moisture_0_to_1cm_m3_m3"] = (
                round(float(moisture), 4) if moisture is not None else None
            )
            
            return {
                "provider": "Open-Meteo Weather Model",
                "utc_offset_seconds": data.get("utc_offset_seconds"),
                "elevation": data.get("elevation"),
                "data_type": "gridded_numerical_model",
                "timestamp": current_raw.get("time") or datetime.now(timezone.utc).isoformat(),
                "avg_max_temperature_c": round(avg_max_temp, 2) if avg_max_temp is not None else None,
                "total_precipitation_mm": round(total_rainfall, 2) if total_rainfall is not None else None,
                "climate_condition": ("Favorable" if avg_max_temp < 35 else "Heat Stress Risk") if avg_max_temp is not None else "Unknown",
                "current": current_conditions,
                "forecast": forecast,
                "alerts": self._build_weather_alerts(forecast),
                "is_live": True,
            }

        # Strict Fail-Closed: Never fabricate synthetic temperature/precipitation when external satellite/API feed fails
        print("[DataFetcher] Live weather observation feed unavailable. Returning unavailable status.")
        return {
            "status": "unavailable",
            "message": "Live weather observations currently unavailable.",
            "is_live": False,
            "current": None,
            "forecast": [],
            "alerts": [],
            "avg_max_temperature_c": None,
            "total_precipitation_mm": None,
            "climate_condition": "Unknown",
        }

    def fetch_agro_climate_context(self, latitude: float, longitude: float) -> Dict[str, Any]:
        """Fetch NASA POWER climatology and Open-Meteo elevation for a point."""
        result: Dict[str, Any] = {"status": "unavailable", "source": "NASA POWER + Open-Meteo Elevation"}
        if httpx is None:
            return result
        try:
            response = httpx.get(
                "https://power.larc.nasa.gov/api/temporal/climatology/point",
                params={
                    "parameters": "PRECTOTCORR,T2M,T2M_MIN,ALLSKY_SFC_SW_DWN",
                    "community": "AG",
                    "longitude": longitude,
                    "latitude": latitude,
                    "format": "JSON",
                }, timeout=5.0,
            )
            response.raise_for_status()
            body = response.json()
            payload = body.get("properties", {}).get("parameter", {})
            rain = payload.get("PRECTOTCORR", {})
            temp = payload.get("T2M", {})
            solar = payload.get("ALLSKY_SFC_SW_DWN", {})
            months = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
            days = (31, 28.25, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
            monthly_rain = [rain.get(m) for m in months]
            annual_rain = None
            if all(isinstance(v, (int, float)) and v >= 0 for v in monthly_rain):
                annual_rain = round(sum(float(v) * days[i] for i, v in enumerate(monthly_rain)), 1)
            annual_temp = temp.get("ANN")
            winter_values = [temp.get("DEC"), temp.get("JAN"), temp.get("FEB")]
            winter_temp = sum(winter_values) / 3 if all(isinstance(v, (int, float)) and v > -90 for v in winter_values) else None
            solar_ann = solar.get("ANN")
            units = body.get("parameters", {}).get("ALLSKY_SFC_SW_DWN", {}).get("units", "")
            factor = {"MJ/m^2/day": 1, "kW-hr/m^2/day": 3.6, "kWh/m^2/day": 3.6}.get(units)
            solar_mj = round(solar_ann * factor, 2) if (
                factor and isinstance(solar_ann, (int, float)) and solar_ann >= 0
            ) else None
            elevation = None
            try:
                elev_resp = httpx.get(
                    "https://api.open-meteo.com/v1/elevation",
                    params={"latitude": latitude, "longitude": longitude}, timeout=4.0,
                )
                elev_resp.raise_for_status()
                elevations = elev_resp.json().get("elevation", [])
                if elevations and elevations[0] is not None:
                    elevation = float(elevations[0])
            except Exception as elev_exc:
                print(f"[DataFetcher] Elevation request failed: {elev_exc}")
            result.update({
                "status": "available",
                "annual_rainfall_mm": annual_rain,
                "mean_annual_temperature_c": float(annual_temp) if isinstance(annual_temp, (int, float)) and annual_temp > -90 else None,
                "mean_winter_temperature_c": round(winter_temp, 1) if winter_temp is not None else None,
                "solar_radiation_mj_m2_day": solar_mj,
                "elevation_m": round(elevation, 1) if elevation is not None else None,
            })
            if annual_rain is None and annual_temp is None and solar_mj is None:
                result["status"] = "unavailable"
        except Exception as exc:
            print(f"[DataFetcher] Agro-climate request failed: {exc}")
        return result

    @staticmethod
    def _build_weather_alerts(forecast: List[Dict[str, Any]]) -> List[Dict[str, str]]:
        """Build IMD-aligned agricultural alerts from forecast thresholds."""
        alerts = []
        for day in forecast:
            t_min = day.get("temperature_min_c")
            t_max = day.get("temperature_max_c")
            precip = day.get("precipitation_mm")
            if t_min is not None and t_min <= 0:
                alerts.append(
                    {
                        "type": "frost",
                        "level": "ORANGE",
                        "severity": "high",
                        "date": day["date"],
                        "message": "Frost risk: protect sensitive crops and irrigation lines.",
                    }
                )
            if precip is not None and precip >= 204.5:
                alerts.append(
                    {
                        "type": "extremely_heavy_rain",
                        "level": "RED",
                        "severity": "extreme",
                        "date": day["date"],
                        "message": "Red Alert — extremely heavy rain (>= 204.5 mm): take immediate action, secure fields and livestock, avoid flooded areas.",
                    }
                )
            elif precip is not None and precip >= 115.6:
                alerts.append(
                    {
                        "type": "very_heavy_rain",
                        "level": "ORANGE",
                        "severity": "high",
                        "date": day["date"],
                        "message": "Orange Alert — very heavy rain (115.6–204.4 mm): clear drainage, delay spraying, protect harvested stock.",
                    }
                )
            elif precip is not None and precip >= 50:
                alerts.append(
                    {
                        "type": "heavy_rain",
                        "level": "YELLOW",
                        "severity": "moderate",
                        "date": day["date"],
                        "message": "Heavy rain expected: improve field drainage and postpone spraying.",
                    }
                )
            if t_max is not None and t_max >= 40:
                alerts.append(
                    {
                        "type": "heat_stroke",
                        "level": "HEAT_STROKE",
                        "severity": "extreme",
                        "date": day["date"],
                        "message": "Heat Wave / Heat Stroke Risk (>= 40°C): avoid outdoor work 11 AM–3 PM, hydrate frequently, protect livestock and young crops.",
                    }
                )
            elif t_max is not None and t_max >= 35:
                alerts.append(
                    {
                        "type": "heat_stress",
                        "level": "YELLOW",
                        "severity": "high",
                        "date": day["date"],
                        "message": "Heat stress risk: irrigate early and monitor livestock and crops.",
                    }
                )
        return alerts

    def fetch_mandi_prices(self, district: str) -> List[Dict[str, Any]]:
        """Fetch verified Agmarknet APMC mandi prices from database (latest valid observation) or live fetcher."""
        from app.core.database import SessionLocal
        from app.models.economics import MarketPriceTrend
        from app.services.agmarknet_fetcher import agmarknet_fetcher
        from app.intelligence.constants import DataQuality

        db = SessionLocal()
        try:
            records = (
                db.query(MarketPriceTrend)
                .filter(
                    MarketPriceTrend.district.ilike(district.strip()),
                    (MarketPriceTrend.source_id.is_(None)) | (MarketPriceTrend.source_id != "demo_seed"),
                    MarketPriceTrend.validation_status != "REJECTED",
                )
                .order_by(MarketPriceTrend.observation_date.desc(), MarketPriceTrend.fetched_at.desc())
                .all()
            )
            if records:
                seen_keys = set()
                results = []
                for r in records:
                    key = (r.commodity_name.lower(), r.mandi_name.lower(), (r.variety or "").lower())
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    is_fresh = bool(r.is_live) and agmarknet_fetcher.is_data_fresh(r.fetched_at)
                    dq = r.data_quality or (DataQuality.LIVE.value if is_fresh else DataQuality.HISTORICAL.value)
                    results.append({
                        "commodity": r.commodity_name,
                        "price_per_quintal": to_unit_aware_quintal_price(float(r.modal_price), r.price_unit),
                        "modal_price": float(r.modal_price),
                        "min_price": float(r.min_price),
                        "max_price": float(r.max_price),
                        "price_unit": r.price_unit,
                        "mandi": r.mandi_name,
                        "trend": "UP" if r.modal_price >= (r.min_price + r.max_price) / 2 else "STABLE",
                        "official_source": r.official_source,
                        "observation_date": r.observation_date.isoformat() if r.observation_date else None,
                        "fetched_at": r.fetched_at.isoformat() if r.fetched_at else None,
                        "is_live": bool(r.is_live),
                        "is_fresh": is_fresh,
                        "data_quality": dq,
                        "validation_status": r.validation_status,
                    })
                return results
        except Exception as e:
            print(f"[DataFetcher] Error querying DB mandi prices: {e}")
        finally:
            db.close()

        # Fallback to agmarknet_fetcher service — preserve truthful is_live / is_fresh / data_quality
        live_records = agmarknet_fetcher.fetch_live_mandi_prices(district=district)
        return [
            {
                "commodity": r["commodity_name"],
                "price_per_quintal": to_unit_aware_quintal_price(r["modal_price"], r["price_unit"]),
                "modal_price": r["modal_price"],
                "min_price": r.get("min_price"),
                "max_price": r.get("max_price"),
                "price_unit": r["price_unit"],
                "mandi": r["mandi_name"],
                "trend": None,
                "official_source": r["official_source"],
                "observation_date": r.get("observation_date"),
                "fetched_at": r["fetched_at"].isoformat() if hasattr(r.get("fetched_at"), "isoformat") else r.get("fetched_at"),
                "is_live": bool(r.get("is_live", False)),
                "is_fresh": bool(r.get("is_fresh", False)),
                "data_quality": r.get("data_quality", DataQuality.STALE.value),
                "validation_status": "VALID",
            }
            for r in live_records
        ]



    def fetch_input_costs(self, district: str) -> Dict[str, float]:
        """Fetches live input costs (Fuel from PPAC, Fertilizer from mFMS, Labour) from verified database tables."""
        from app.core.database import SessionLocal
        from app.models.economics import FuelPriceIndex, FertilizerPriceIndex, LabourRateIndex

        db = SessionLocal()
        try:
            # 1. Fuel from PPAC (newest effective_date first, nulls last across SQLite/PostgreSQL)
            fuel = (
                db.query(FuelPriceIndex)
                .filter(FuelPriceIndex.district.ilike(district.strip()))
                .order_by(
                    FuelPriceIndex.effective_date.is_(None),
                    FuelPriceIndex.effective_date.desc(),
                    FuelPriceIndex.updated_at.desc(),
                )
                .first()
            )
            diesel = float(fuel.diesel_rate_per_liter) if fuel else None

            # 2. Fertilizer from mFMS
            urea = (
                db.query(FertilizerPriceIndex)
                .filter(FertilizerPriceIndex.fertilizer_type.ilike("%urea%"))
                .order_by(FertilizerPriceIndex.updated_at.desc())
                .first()
            )
            urea_mrp = float(urea.official_mrp_per_bag) if urea else None

            # 3. Labour rates
            labour = (
                db.query(LabourRateIndex)
                .filter(
                    LabourRateIndex.district.ilike(district.strip()),
                    LabourRateIndex.classification == "NEGOTIATED",
                    LabourRateIndex.rate_per_day_inr.isnot(None),
                )
                .order_by(LabourRateIndex.updated_at.desc())
                .first()
            )
            labour_rate = float(labour.rate_per_day_inr) if labour else None

            return {
                "diesel_price_per_liter": diesel,
                "urea_bag_price": urea_mrp,
                "labour_rate_per_day": labour_rate,
                "status": "available" if (diesel and urea_mrp and labour_rate) else "unavailable",
            }
        except Exception as e:
            print(f"[DataFetcher] Error querying input costs: {e}")
            return {
                "diesel_price_per_liter": None,
                "urea_bag_price": None,
                "labour_rate_per_day": None,
                "status": "unavailable",
            }
        finally:
            db.close()



data_fetcher_service = DataFetcherService()
