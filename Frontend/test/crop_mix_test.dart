import 'package:flutter_test/flutter_test.dart';
import 'package:agrikey/models/farm.dart';
import 'package:agrikey/utils/crop_mix.dart';

void main() {
  test('only confirmed planted acreage counts', () {
    Plot plot(String id, double a, bool planted) => Plot(
        plotName: id,
        acreage: a,
        farmerConfirmed: true,
        cropSowed: planted,
        currentCrop: id);
    expect(
        localMix([
          plot('paddy', 3, true),
          plot('banana', 1, true),
          plot('ginger', 6, false)
        ]),
        {'paddy': .75, 'banana': .25});
  });
  test('price sensitivity includes sunk costs', () {
    expect(
        stress({
          'expected_net_profit_inr': 100,
          'total_cultivation_cost_inr': 1100
        }),
        -20);
  });
  test('skip concentrated alternatives only with current local evidence', () {
    final status = {
      'plot_state': 'Kerala',
      'plot_district': 'Palakkad',
      'planting': {
        'month': '2026-12',
        'state': 'Kerala',
        'district': 'Palakkad',
        'concentrated': ['paddy', 'banana']
      }
    };
    String advice(String date) => planText(
        ['paddy', 'banana', 'ginger'],
        {'paddy': 'Rice', 'banana': 'Banana', 'ginger': 'Ginger'},
        {},
        commonCrops(status, date),
        false);
    expect(advice('2026-12-27'), contains('Ginger'));
    expect(advice('2027-01-01'), contains('Banana'));
    status['plot_district'] = 'Other';
    expect(advice('2026-12-27'), contains('Banana'));
  });
}
