import 'package:agrikey/models/farm.dart';
import 'package:agrikey/utils/farm_income.dart';
import 'package:agrikey/utils/district_output_cost.dart';
import 'package:agrikey/utils/district_returns.dart';
import 'package:agrikey/utils/plot_dialogue.dart';
import 'package:agrikey/utils/seasonal_fit.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  const banana = SeasonalFit('banana', true, true, 360, 7, 6);
  const paddy = SeasonalFit('paddy', true, true, 120, 7, 6);
  final today =
      DateTime.now().toUtc().add(const Duration(hours: 5, minutes: 30));
  final day = today.toIso8601String().substring(0, 10);
  Map field(
          {String district = 'Palakkad',
          num acres = 1,
          String window = 'PUNCHA'}) =>
      {
        'plot_state': 'Kerala',
        'plot_district': district,
        'plot_id': 3,
        'telemetry': {
          'area_acres': acres,
          'seasonal_details': {
            'banana': {'window': 'ALL_SEASON'},
            'paddy': {'window': window}
          }
        }
      };
  test('only recent repeated harvests on this plot can lower a planning yield',
      () {
    final status = field();
    final history = <String, dynamic>{
      'source': 'FARMER_CONFIRMED',
      'latest': day,
      'harvests': 3,
      'yield_t_ha': 2
    };
    final telemetry = status['telemetry'];
    telemetry['yield_plot_id'] = 3;
    telemetry['plot_yields'] = {'paddy': history};
    SurveyMargin read() => SurveyMargin.forFit(status, paddy)!;
    final lower = read();
    expect(lower.saleKg, closeTo(2000 * .40468564224 * .94, .001));
    expect(lower.buyerTarget(false), contains('3 harvests here'));
    expect(lower.output, SurveyMargin.forFit(field(), paddy)!.output);
    expect(lower.offer(30, false),
        contains('₹${lower.paidCost - (lower.saleKg! * 30).round()} loss'));
    expect(lower.offer(30, false), contains('second buyer'));
    expect(lower.offer(30, true), contains('നഷ്ടം'));
    for (final price in [double.nan, double.infinity, -1.0, 0.0, 100001.0]) {
      expect(lower.offer(price, false), isNull);
    }
    telemetry['yield_plot_id'] = 4;
    expect(read().harvests, 0);
    telemetry['yield_plot_id'] = 3;
    for (final changes in [
      {'harvests': 2},
      {'source': 'UNKNOWN'},
      {'latest': '2000-01-01'},
      {'latest': '2100-01-01'},
      {'latest': null},
      {'yield_t_ha': 100},
      {'yield_t_ha': double.nan},
      {'yield_t_ha': -1}
    ]) {
      telemetry['plot_yields'] = {
        'paddy': {...history, ...changes}
      };
      expect(read().harvests, 0, reason: changes.toString());
    }
  });
  test('new quote reprices the smaller volume without altering costs', () {
    final status = field()
      ..['recent_plot_quotes'] = {
        'Banana': {
          'district': 'Palakkad',
          'day': day,
          'source': 'Agmarknet',
          'markets': 2,
          'inr_per_kg': 70
        }
      };
    final before = SurveyMargin.forFit(status, banana)!;
    status['telemetry']['yield_plot_id'] = 3;
    status['telemetry']['plot_yields'] = {
      'banana': {
        'source': 'FARMER_CONFIRMED',
        'latest': day,
        'harvests': 4,
        'yield_t_ha': 8
      }
    };
    final after = SurveyMargin.forFit(status, banana)!;
    expect(after.output, (8000 * .40468564224 * .9 * 70).round());
    expect(after.cost, before.cost);
    expect(after.net, lessThan(before.net));
    expect(after.basis(false), contains('4 harvests on this plot'));
  });
  test('all Palakkad output and full costs match original survey references',
      () {
    expect(districtOutputCost.values.fold<int>(0, (n, d) => n + d.length), 83);
    for (final old in palakkadReturns.where(
        (r) => const {'paddy', 'banana', 'ginger', 'tapioca'}.contains(r.id))) {
      final key = old.season == null
          ? old.id
          : ['VIRIPPU', 'MUNDAKAN', 'PUNCHA'][old.season!];
      expect(districtOutputCost[key]?['Palakkad'], (old.output, old.cost));
    }
  });
  test('plot scale, season and geographic coverage apply before ranking', () {
    final b = SurveyMargin.forFit(field(), banana)!;
    final p = SurveyMargin.forFit(field(), paddy)!;
    expect(b.net, greaterThan(0));
    expect(p.net, lessThan(0));
    expect(p.paidCost, (68573 * .40468564224).round());
    expect(p.afterPaidCosts, greaterThan(0));
    expect(p.headline(false), contains('above paid costs'));
    expect(p.headline(false), contains('loss'));
    expect(SurveyMargin.forFit(field(acres: 2), banana)!.net,
        closeTo(b.net * 2, 2));
    expect(SurveyMargin.forFit(field(window: 'RABI'), paddy), isNull);
    expect(
        SurveyMargin.forFit(
            field(district: 'Wayanad', window: 'VIRIPPU'), paddy),
        isNull);
    expect(
        SurveyMargin.forFit(field()..['cache_expired'] = true, paddy), isNull);
    final fits = [paddy, banana];
    orderSurveyOptions(fits, {'paddy': p, 'banana': b});
    expect(fits.first, banana);
  });
  test(
      'dated market scenario uses expected saleable yield and refuses stale or mismatched prices',
      () {
    final quote = <String, dynamic>{
      'district': 'Palakkad',
      'day': day,
      'source': 'Agmarknet',
      'markets': 2,
      'inr_per_kg': 60
    };
    final data = field()..['recent_plot_quotes'] = {'Banana': quote};
    SurveyMargin read() => SurveyMargin.forFit(data, banana)!;
    final m = read();
    expect(m.output, (11.565 * 1000 * .9 * .40468564224 * 60).round());
    expect(m.cost, (536501 * .40468564224).round());
    expect(m.headline(false), contains(day));
    expect(m.basis(false), contains('Break even'));
    quote['district'] = 'Kollam';
    expect(read().scenario, isNull);
    quote['district'] = 'Palakkad';
    quote['day'] = '2020-01-01';
    expect(read().scenario, isNull);
    quote['day'] =
        today.add(const Duration(days: 1)).toIso8601String().substring(0, 10);
    expect(read().scenario, isNull);
  });
  test('livelihood actions and voice follow the saved farm and purpose', () {
    final farm = SavedFarmProfile(farmerProfileId: 1, livestock: [
      Livestock(animalType: 'Cow', headCount: 2)
    ], poultry: [
      Poultry(birdType: 'Hen', birdCount: 15)
    ], aquaculture: [
      Aquaculture(pondName: 'A', pondSizeAcres: .2, fishSpecies: 'Tilapia')
    ]);
    final advice = incomeSteps(farm, 'Paddy', false);
    expect(advice[FarmUnit.animals], contains('straw'));
    expect(
        incomeSteps(farm, 'Banana', false)[FarmUnit.animals], contains('milk'));
    final chat = PlotDialogue(
        () => (
              planted: 'Paddy',
              suggested: null,
              summary: '',
              rain: null,
              price: null,
              reason: null
            ),
        false,
        household: () => advice);
    expect(chat.answer('my farm'), contains('straw'));
    expect(chat.answer('fish'), contains('Tilapia'));
    expect(chat.answer('കോഴി'), contains('egg'));
    expect(incomeSteps(null, 'Paddy', false), isEmpty);
    expect(
        incomeSteps(
            SavedFarmProfile(
                farmerProfileId: 2,
                poultry: [Poultry(birdType: 'Duck', birdCount: 0)]),
            'Paddy',
            true),
        isEmpty);
  });
}
