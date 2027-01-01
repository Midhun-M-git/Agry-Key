import 'package:flutter_test/flutter_test.dart';
import 'package:agrikey/models/farm.dart';
import 'package:agrikey/utils/crop_mix.dart';

void main() {
  test('risk preferences, price thresholds and losses use the same harvest',
      () {
    Map row(int net, int low) => {
          'expected_net_profit_inr': net,
          'conservative_return_inr': low,
          'total_cultivation_cost_inr': 1000,
          'expected_price_inr_per_tonne': 20000,
        };
    final rows = {
      'a': row(800, -250),
      'b': row(500, 100),
      'c': row(400, 200),
      'd': row(-10, -100)
    };
    expect(rankedReturns(rows, 'BALANCED'), ['b', 'c', 'a']);
    expect(rankedReturns(rows, 'CONSERVATIVE'), ['c', 'b', 'a']);
    expect(rankedReturns(rows, 'AGGRESSIVE'), ['a', 'b', 'c']);
    expect(breakEvenPrice(rows['b']!), '13.34');
    expect(breakEvenPrice(rows['d']!), isNull);
    expect(projectedSale(rows['b']), isNull);
    final verified = {...rows['b']!, 'forecast_verified': true};
    final sale = projectedSale(verified)!;
    expect(sale.kg, 75);
    expect(projectedOffer(sale, 20, false), contains('₹500 left'));
    expect(projectedOffer(sale, 10, true), contains('₹250 നഷ്ടം'));
    expect(projectedOffer(sale, double.nan, false), isNull);
    expect(projectedSale({...verified, 'price_is_stale': true}), isNull);
    rows['b']!.remove('conservative_return_inr');
    expect(rankedReturns(rows, 'BALANCED').first, 'a');
  });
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
  test(
      'spoken reasons follow the risk rule, shared stress test and tie breakers',
      () {
    final rows = {
      'paddy': <String, num>{
        'expected_net_profit_inr': 800,
        'conservative_return_inr': -50,
        'total_cultivation_cost_inr': 9000
      },
      'banana': <String, num>{
        'expected_net_profit_inr': 600,
        'conservative_return_inr': 50,
        'total_cultivation_cost_inr': 1000
      }
    };
    const names = {'paddy': 'Rice', 'banana': 'Banana'};
    String why(String pref, {bool ml = false}) =>
        rankHarvests(rows, pref, names, ml, common: {'paddy'}).why!;
    expect(
        why('BALANCED'), contains('Banana has ₹50 left and Rice has ₹50 loss'));
    expect(why('AGGRESSIVE'), contains('₹800 left for Rice'));
    rows['banana']!.remove('conservative_return_inr');
    expect(why('CONSERVATIVE'), contains('Rice has ₹180 loss'));
    expect(why('BALANCED', ml: true), contains('10 ശതമാനം'));
    rows['paddy']!['expected_net_profit_inr'] = 600;
    expect(why('AGGRESSIVE'), contains('costs less'));
    rows['paddy']!['total_cultivation_cost_inr'] = 1000;
    expect(why('AGGRESSIVE'), contains('already common'));
    rows.remove('banana');
    expect(rankHarvests(rows, 'AGGRESSIVE', names, false).why, isNull);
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
