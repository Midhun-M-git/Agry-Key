import 'dart:convert';
import 'package:agrikey/utils/harvest_check.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('only comparable plot estimates leave the screen, with no identifiers',
      () {
    final status = {
      'plot_id': 523,
      'owner': 'private',
      'telemetry': {'area_acres': 2.75}
    };
    final row = {
      'crop_id': 'paddy',
      'cost_basis': 'A2',
      'forecast_verified': true,
      'price_is_stale': false,
      'price_source_type': 'VALIDATED_FORECAST',
      'total_cultivation_cost_inr': 34789.26,
      'expected_net_profit_inr': -5890.82
    };
    final forecast = harvestForecast(status, row)!;
    final packet = jsonDecode(exportForecast(forecast));
    expect(
        packet.keys,
        unorderedEquals([
          'kind',
          'version',
          'crop',
          'acres',
          'basis',
          'cost_paise',
          'net_paise',
          'id',
          'saved_utc'
        ]));
    expect(packet['cost_paise'], 3478926);
    expect(packet['net_paise'], -589082);
    expect(DateTime.parse(packet['saved_utc']).isUtc, isTrue);
    expect(harvestForecast({...status, 'cache_expired': true}, row), isNull);
    expect(harvestForecast({...status, 'telemetry': {}}, row), isNull);
    for (final patch in [
      {'forecast_verified': false},
      {'price_is_stale': true},
      {'cost_basis': 'unknown'},
      {'price_source_type': 'MSP'}
    ]) {
      expect(harvestForecast(status, {...row, ...patch}), isNull);
    }
  });
}
