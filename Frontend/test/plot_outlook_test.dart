import 'package:agrikey/models/weather.dart';
import 'package:agrikey/utils/plot_outlook.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  final now = DateTime.utc(2026, 12, 26, 20);
  test('rain uses India date, ignores invalid and distant probabilities', () {
    ForecastDay day(int d, double p) => ForecastDay(
        date: '2026-12-$d',
        minTemp: 20,
        maxTemp: 32,
        condition: 'rain',
        rainfallProbability: p);
    expect(
        rainOutlook(
            [day(26, 99), day(27, 30), day(28, 80), day(29, 123), day(30, 99)],
            now,
            false),
        contains('28/12 • 80%'));
    expect(rainOutlook([], now, false), isNull);
  });
  test('only verified in-date plot crop range is converted to kg', () {
    final row = {
      'crop_id': 'paddy',
      'forecast_verified': true,
      'price_source_type': 'VALIDATED_FORECAST',
      'price_is_stale': false,
      'total_cultivation_cost_inr': 200,
      'expected_net_profit_inr': 100,
      'price_target_date': '2027-01-01',
      'price_lower_inr_per_tonne': 21000,
      'price_upper_inr_per_tonne': 24500
    };
    final status = {
      'byCrop': {'paddy': row}
    };
    expect(priceOutlook(status, 'Paddy', now, false),
        contains('₹21.00–₹24.50/kg'));
    expect(priceOutlook(status, 'Banana', now, false), isNull);
    expect(priceOutlook(status, 'Paddy', DateTime.utc(2027, 2), false), isNull);
    row['price_is_stale'] = true;
    expect(priceOutlook(status, 'Paddy', now, false), isNull);
  });
}
