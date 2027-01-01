import 'package:agrikey/services/market_service.dart';
import 'package:agrikey/services/tts_service.dart';
import 'package:agrikey/utils/farm_intent.dart';
import 'package:agrikey/utils/crop_brief.dart';
import 'package:agrikey/utils/crop_scenario.dart';
import 'package:agrikey/utils/district_reference.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  final now = DateTime.utc(2026, 12, 17);
  Map row(String market, num price,
          {String date = '2026-12-16', String unit = 'quintal'}) =>
      {
        'crop': 'Banana',
        'district': 'Palakkad',
        'state': 'Kerala',
        'validation_status': 'VALID',
        'official_source': 'AGMARKNET',
        'unit': unit,
        'mandi': market,
        'observation_date': date,
        'modal_price': price
      };
  final quotes = localQuotes([
    row('A', 4000),
    row('B', 5000),
    row('A', 4400),
    row('C', 9000, date: '2026-12-15')
  ], 'Palakkad', now);
  final status = <String, dynamic>{
    'plot_state': 'Kerala',
    'plot_district': 'Palakkad',
    'plot_soil': 'LATERITE',
    'telemetry': {
      'area_acres': 0.88,
      'soilgrids': {'ph_level': 5.8},
      'open_meteo': {'temperature_c': 30},
      'seasonal_candidates': ['banana', 'paddy']
    },
    'district_yield_history': {
      'Banana': {
        'value': 11.565,
        'unit': 't/ha',
        'applicable_season': '2023-24',
        'source': 'Kerala DES EARAS',
        'region': 'Palakkad',
        'missing_status': 'AVAILABLE'
      }
    }
  };
  test('offline district estimates need a confirmed plot and a local quote',
      () {
    final local = {...status, 'calendar_only': true, 'irrigation': true}
      ..remove('district_yield_history');
    addDistrictReference(local, 'Palakkad', null);
    expect(cropScenarios(local, quotes, null), isEmpty);
    addDistrictReference(local, 'Palakkad', 42);
    expect(cropScenarios(local, {}, null), isEmpty);
    final preview = cropScenarios(local, quotes, null).single;
    expect(preview.historicalPreview, isTrue);
    expect(preview.ready, isFalse);
    expect(preview.yieldRate, 11.565);
    expect(preview.minimumBid(5000), '21.42');
    expect(cropScenarios({...local, 'plot_district': 'Thrissur'}, quotes, null),
        isEmpty);
  });
  test('a matching laboratory sample can rule out a grid-based match', () {
    final updated = {
      ...status,
      'telemetry': {
        ...status['telemetry'],
        'screening_soil': {'ph_level': 8.5}
      }
    };
    expect(cropScenarios(updated, quotes, null), isEmpty);
  });
  test('only repeated plot evidence can lower the planning yield', () {
    CropScenario estimate(int count, num yieldRate) => cropScenarios({
          ...status,
          'plot_id': 1,
          'telemetry': {
            ...status['telemetry'],
            'yield_plot_id': 1,
            'plot_yields': {
              'banana': {
                'source': 'FARMER_CONFIRMED',
                'harvests': count,
                'latest':
                    DateTime.now().toUtc().toIso8601String().split('T').first,
                'yield_t_ha': yieldRate
              }
            }
          }
        }, quotes, null)
            .single;
    final baseline = estimate(1, 8);
    expect(baseline.yieldRate, 11.565);
    expect(estimate(3, 8).margin, lessThan(baseline.margin));
    expect(estimate(3, 16).margin, baseline.margin);
    expect(estimate(3, 8).plotHarvests, 3);
  });
  test(
      'indirect utterances use local intent and clarify rather than assume money',
      () {
    final model = FarmIntentModel.instance;
    final cases = {
      'I am worried there won’t be enough left after paying the driver':
          FarmIntent.transport,
      'my savings might not be enough': FarmIntent.cash,
      'I cannot go through another loss again': FarmIntent.uncertainty,
      'ഇനിയും ഒരു നഷ്ടം താങ്ങാൻ പറ്റില്ല': FarmIntent.uncertainty,
      'ente kayyil paisa kurava': FarmIntent.cash,
      'മുടക്കിയ പണം തിരിച്ചു കിട്ടുമോ': FarmIntent.recovery,
      'why is this plant yellow': FarmIntent.other,
      'tell me about rainfall': FarmIntent.other,
    };
    expect(
        {for (final question in cases.keys) question: model.classify(question)},
        cases);
    final s = cropScenarios(status, quotes, null).single;
    final b = CropBrief(
        name: 'Banana',
        ml: false,
        leading: true,
        cost: s.cost,
        earnings: s.margin,
        scenario: s);
    final chat = FarmConversation(b);
    expect(chat.answer('I cannot go through another loss again'),
        contains('fair price'));
    expect(chat.answer('the price'), contains(b.money(s.downside)));
    chat.answer('reset');
    expect(chat.answer(cases.keys.first), contains('driver'));
    expect(chat.answer('5000'), contains(b.money(s.margin - 5000)));
  });
  test(
      'conversation remembers prices and replaces extra costs without double counting',
      () {
    final s = cropScenarios(status, quotes, null).single;
    final b = CropBrief(
        name: 'Banana',
        ml: false,
        leading: true,
        cost: s.cost,
        earnings: s.margin,
        scenario: s);
    final chat = FarmConversation(b);
    expect(chat.answer('yes'), contains('extra'));
    expect(chat.answer('₹5,000'), contains(b.money(s.margin - 5000)));
    expect(chat.answer('transport 5000'), contains(b.money(s.margin - 5000)));
    expect(
        chat.answer('price drops 20%'), contains(b.money(s.downside - 5000)));
    expect(chat.answer('what is left?'), contains(b.money(s.downside - 5000)));
    for (final detailed in [true, false]) {
      expect(chat.explainEstimate(detailed: detailed),
          contains(b.money(s.downside - 5000)));
    }
    expect(chat.answer('my budget'), contains('rupees'));
    expect(chat.answer('70000'), contains(b.money(s.cost + 5000 - 70000)));
    expect(chat.answer('yes'), contains('No second crop'));
    expect(chat.answer('reset'), b.intro);
    expect(chat.answer('profit'), contains(b.money(s.margin)));
    expect(chat.answer('extra costs 10 km'), contains('one total'));
    expect(chat.answer('extra costs 10%'), contains('one figure'));
  });
  test('Malayalam conversation calculates the same whole-plot figures', () {
    final s = cropScenarios(status, quotes, null).single;
    final b = CropBrief(
        name: 'വാഴ',
        ml: true,
        leading: true,
        cost: s.cost,
        earnings: s.margin,
        scenario: s);
    final chat = FarmConversation(b);
    expect(chat.answer('അധിക ചെലവ്'), contains('എത്ര രൂപ'));
    expect(chat.answer('5000 രൂപ'), contains(b.money(s.margin - 5000)));
    expect(chat.answer('കിലോയ്ക്ക് 40 രൂപ'),
        contains(b.money((s.saleKg * 40).round() - s.cost - 5000)));
    expect(chat.answer('ലാഭം'),
        contains(b.money((s.saleKg * 40).round() - s.cost - 5000)));
  });
  test('voice follows the selected plot in both languages, including losses',
      () {
    final s = cropScenarios(status, quotes, null).single;
    for (final ml in [false, true]) {
      final b = CropBrief(
          name: ml ? 'വാഴ' : 'Banana',
          ml: ml,
          leading: true,
          cost: s.cost,
          earnings: s.margin,
          scenario: s);
      expect(b.money(109110), '₹1,09,110');
      expect(b.reply(ml ? 'ലാഭം എത്ര?' : 'How much can I earn?'),
          contains(b.money(s.margin)));
      expect(b.reply(ml ? 'വില 20% കുറഞ്ഞാൽ' : 'price drops 20%'),
          contains(b.money(s.downside)));
      expect(b.reply(ml ? 'വില 100% കുറഞ്ഞാൽ' : 'price falls 100%'),
          contains(ml ? 'നഷ്ടം' : 'loss'));
      expect(b.reply('price drops 101%'), isNull);
      expect(b.reply('another crop profit'), isNull);
      expect(b.reply('what if I get 40 rupees per kg'),
          contains(b.money((40 * s.saleKg).round() - s.cost)));
      for (final prompt in b.prompts) {
        expect(b.reply(prompt), isNotNull);
      }
    }
  });
  test('saved quotes keep dates, commodity, district and source separate', () {
    final saved = savedPlotQuotes([
      for (final data in [
        row('A', 4000),
        row('B', 5000),
        row('a ', 4400),
        row('A', 9000, date: '2026-11-01'),
        {...row('C', 9900), 'crop': 'Banana (Green)'},
        {...row('D', 9900), 'validation_status': 'PENDING'},
        {...row('E', 9900), 'official_source': 'Demo AGMARKNET'},
        {...row('F', 9900), 'district': 'Thrissur'},
        {...row('G', 9900), 'unit': 'bunch'},
      ])
        MarketPrice.fromJson(Map<String, dynamic>.from(data))
    ], 'Palakkad', now);
    expect(saved.keys, ['Banana']);
    expect(saved['Banana'], (price: 46.0, day: '2026-12-16', markets: 2));
    final planning = <String, dynamic>{'plot_state': 'Kerala'};
    mergePlotQuotes(planning, 'Palakkad', saved);
    expect(planning['recent_plot_quotes']['Banana']['inr_per_kg'], 46);
    mergePlotQuotes(planning, 'Palakkad',
        {'Banana': (price: 25.0, day: '2026-12-15', markets: 3)});
    expect(planning['recent_plot_quotes']['Banana']['inr_per_kg'], 46);
  });

  test('Malayalam speech retains paise and says the sale unit', () {
    expect(TTSService.malayalamAmounts('₹51.05/കിലോ. ₹1,20,000.00 മിച്ചം.'),
        'കിലോയ്ക്ക് 51 രൂപ 5 പൈസ. 120000 രൂപ മിച്ചം.');
    expect(TTSService.malayalamAmounts('₹0.5/kg'), 'കിലോയ്ക്ക് 0 രൂപ 50 പൈസ');
  });

  test('latest district median gives each market equal weight', () {
    expect(quotes['Banana']?.price, 46);
    expect(quotes['Banana']?.markets, 2);
    expect(
        localQuotes([row('A', 40, unit: 'kg')], 'Palakkad', now)['Banana']
            ?.price,
        40);
    expect(
        localQuotes([
          row('A', 40, date: '2026-11-30'),
          row('B', 40, date: '2026-12-18'),
          row('C', 20, unit: 'piece')
        ], 'Palakkad', now),
        isEmpty);
    expect(localQuotes([row('A', 1000)], 'Thrissur', now), isEmpty);
  });
  test(
      'local yield, grade losses, plot size and district cost determine margin',
      () {
    final s = cropScenarios(status, quotes, 'Paddy').single;
    expect(s.canCompare, isTrue);
    expect(s.saleKg, closeTo(0.88 * 0.40468564224 * 11565 * 0.9, 0.001));
    expect(s.cost, (0.88 * 0.40468564224 * 208841).round());
    expect(s.fertilizer, (0.88 * 0.40468564224 * 57130).round());
    expect(s.margin, (s.saleKg * 46).round() - s.cost);
    expect(s.breakEven, s.cost / s.saleKg);
    expect(
        cropScenarios(status,
                {'Banana': (price: 1.0, markets: 1, day: '2026-12-16')}, null)
            .single
            .margin,
        isNegative);
  });
  test('loamy plot can rank banana unless forecast temperatures disagree', () {
    final plot = {...status, 'plot_soil': 'LOAMY'};
    final option = cropScenarios(plot, quotes, null).single;
    expect(option.canCompare, isTrue);
    expect(option.downside, (option.saleKg * 46 * .8).round() - option.cost);
    plot['telemetry'] = {
      ...status['telemetry'] as Map,
      'crop_outlook': {
        'banana': {'forecast_days': 7, 'temperature_days_in_range': 6}
      }
    };
    expect(cropScenarios(plot, quotes, null).single.canCompare, isFalse);
  });
  test('legacy loam terminology never hides a second exclusion', () {
    final reasons = [
      "Soil type 'LOAMY' is incompatible with Banana (supported: ALLUVIAL).",
      'total_crop_water_demand_m3_per_ha',
      'drainage'
    ];
    final plot = {
      ...status,
      'plot_soil': 'LOAMY',
      'crop_financial_gate_results': [
        {
          'crop_id': 'banana',
          'blocking_evidence': ['crop_feasibility'],
          'explanation': reasons
        }
      ]
    };
    expect(cropScenarios(plot, quotes, null).single.canCompare, isTrue);
    reasons.add('Water supply insufficient');
    expect(cropScenarios(plot, quotes, null), isEmpty);
  });
  test('unknowns and hard exclusions cannot generate a top choice', () {
    expect(cropScenarios(status, quotes, 'banana'), isEmpty);
    expect(cropScenarios(status, {}, null), isEmpty);
    for (final patch in [
      {'irrigation': false},
      {'lab_ph': 9.0},
      {'budget': 1000},
      {'calendar_only': true},
      {'district_yield_history': {}},
      {'plot_district': 'Thrissur'},
      {
        'telemetry': {...status['telemetry'] as Map, 'area_acres': 0.01}
      },
      {
        'crop_financial_gate_results': [
          {
            'crop_id': 'banana',
            'blocking_evidence': ['crop_feasibility']
          }
        ]
      }
    ]) {
      expect(cropScenarios({...status, ...patch}, quotes, null), isEmpty);
    }
    expect(
        cropScenarios({...status, 'plot_soil': 'CLAY'}, quotes, null)
            .single
            .canCompare,
        isFalse);
  });
}
