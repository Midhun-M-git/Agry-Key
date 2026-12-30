from datetime import timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.economics import MarketPriceTrend
from app.routers.decision import recent_plot_quotes, today_ist


def test_recent_quotes_are_scoped_dated_and_weight_each_market_once():
    engine = create_engine("sqlite://")
    MarketPriceTrend.__table__.create(engine)
    with Session(engine) as db:
        def add(market, amount, days=0, variety="", district="Palakkad",
                unit="kg", source="Agmarknet"):
            db.add(MarketPriceTrend(
                state="Kerala", district=district, commodity_name="Banana", sector="CROP",
                mandi_name=market, modal_price=amount, min_price=amount, max_price=amount, price_unit=unit,
                observation_date=today_ist() - timedelta(days=days), variety=variety,
                official_source=source, validation_status="VALID",
            ))
        add("A", 20, variety="a")
        add("A", 40, variety="b")
        add("B", 5000, unit="quintal")
        add("C", 99, days=1)
        add("D", 25, district="Thrissur", days=8)
        add("E", 91, source="Agmarknet demo")
        add("F", 81, days=-1)
        db.flush()
        assert recent_plot_quotes(db, "Kerala", "Palakkad") == {
            "Banana": {"day": today_ist().isoformat(), "source": "Agmarknet",
                       "district": "Palakkad", "inr_per_kg": 40, "markets": 2}
        }
        assert recent_plot_quotes(db, "Kerala", "Thrissur") == {}
        assert recent_plot_quotes(db, "Tamil Nadu", "Palakkad") == {}
