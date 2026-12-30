import 'package:agrikey/i18n/translations.dart';
import 'package:agrikey/services/mic_turn.dart';
import 'package:agrikey/services/tts_service.dart';
import 'package:agrikey/utils/buyer_comparison.dart';
import 'package:agrikey/utils/crop_mix.dart';
import 'package:agrikey/utils/farm_income.dart';
import 'package:agrikey/utils/plot_dialogue.dart';
import 'package:agrikey/widgets/crop_options.dart';
import 'package:agrikey/widgets/farm_voice.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

Map<String, dynamic> row(String crop, int cost, int net) => {
      'forecast_verified': true,
      'crop_name': crop,
      'crop_id': crop,
      'expected_net_profit_inr': net,
      'total_cultivation_cost_inr': cost,
      'expected_price_inr_per_tonne': 22000,
      'crop_duration_days': 120
    };

void main() {
  test('dairy and egg prompts lock the unit even with bare numbers', () {
    final b = BuyerComparison(false);
    expect(b.reply('compare milk'), contains('per litre'));
    expect(b.reply('40 per kilo'), contains('first buyer'));
    expect(b.reply('40'), contains('How many litres'));
    b.reply('25');
    b.reply('30');
    b.reply('41');
    expect(b.reply('100'), contains('first pays 45 rupees more'));
    b.reply('compare eggs');
    expect(b.reply('5.50'), contains('How many eggs'));
  });
  test('recognition and playback resolve the same locale for every language',
      () {
    for (final l in supportedLanguages) {
      for (final name in [
        l.nativeName,
        l.englishName,
        l.code,
        l.speechLocale,
        l.speechLocale.replaceAll('_', '-')
      ]) {
        expect(MicTurn.localeFor(name), l.speechLocale);
        expect(TTSService.getLocaleForLanguage(name),
            l.speechLocale.replaceAll('_', '-'));
      }
    }
  });
  test('A higher bid can pay less after transport, with fraction rates', () {
    final buyer = BuyerComparison(false);
    expect(buyer.reply('30 per kg'), isNull);
    buyer.reply('compare buyers');
    expect(buyer.reply('₹42.50/kg'), contains('How many kg'));
    expect(buyer.reply('1000 litres'), contains('How many kg'));
    expect(buyer.reply('1000 kg'), contains('42500 rupees'));
    expect(buyer.reply('1,500'), contains('second offer'));
    expect(buyer.reply('42 per egg'), contains('second offer'));
    expect(buyer.reply('₹ 42'), contains('42000 rupees'));
    expect(buyer.reply('120.50'), contains('second pays 879.50 rupees more'));
    expect(buyer.active, isFalse);
    expect(buyer.reply('1000'), isNull);
  });

  test('Spoken milk, eggs and Malayalam offers use a single common quantity',
      () {
    for (final pair in [
      ('6 per egg', '200 eggs'),
      ('6 per litre', '200 litres'),
      ('six per kilo', '200 kilos'),
      ('കിലോയ്ക്ക് ആറ് രൂപ', '൨൦൦ കിലോ')
    ]) {
      final buyer = BuyerComparison(true);
      buyer.reply('വില താരതമ്യം ചെയ്യൂ');
      buyer.reply(pair.$1);
      buyer.reply(pair.$2);
      buyer.reply('പൂജ്യം');
      buyer.reply('൭');
      expect(buyer.reply('250'), contains('ആദ്യത്തേതിൽ 50 രൂപ കൂടുതൽ'));
    }
  });

  test('invalid amounts, unit changes, cancellation and whole-lot totals', () {
    final b = BuyerComparison(false);
    b.reply('compare buyers');
    for (final x in [
      '-12',
      '₹5 or ₹6',
      '0',
      '1.253',
      '25 per crate',
      '100 kg'
    ]) {
      expect(b.reply(x), contains('first offer'));
    }
    b.reply('1000');
    b.reply('50');
    expect(b.reply('2 per kg'), contains('in total'));
    b.reply('950');
    expect(b.reply('zero'), contains('Both are equal'));
    b.reply('compare offers');
    b.reply('10 per litre');
    b.reply('cancel');
    expect(b.active, isFalse);
    b.reply('compare offers');
    b.reply('15');
    b.reply('16');
    b.reply('10');
    expect(b.reply('20'), contains('Neither'));
  });

  test('farm survey uses full cost for the target and distinguishes paid costs',
      () {
    const comparison =
        SurveyMargin('Palakkad', 12000, 10000, 6000, saleKg: 300);
    expect(comparison.buyerTarget(false), contains('33.34/kg'));
    expect(comparison.offer(25, false), contains('₹2500 loss'));
  });

  test('only equal economic choices use the local participation tie breaker',
      () {
    final rows = {
      'paddy': row('paddy', 3000, 4000),
      'banana': row('banana', 3000, 4000)
    };
    expect(rankedReturns(rows, 'BALANCED', common: {'paddy'}).first, 'banana');
    rows['paddy']!['total_cultivation_cost_inr'] = 2900;
    expect(rankedReturns(rows, 'BALANCED', common: {'paddy'}).first, 'paddy');
    expect(harvestSummary({...rows['paddy']!, 'price_is_stale': true}, false),
        isNull);
    expect(
        downsideSummary({...rows['paddy']!, 'forecast_verified': false}, false),
        isNull);
  });

  testWidgets(
      'compact recommendation, spoken estimate, downside and local alternative agree',
      (tester) async {
    final key = GlobalKey<CropOptionsState>();
    final month = DateTime.now()
        .toUtc()
        .add(const Duration(hours: 5, minutes: 30))
        .toIso8601String()
        .substring(0, 7);
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
                child: CropOptions(key: key, compact: true, status: {
      'plot_state': 'Kerala',
      'plot_district': 'Palakkad',
      'irrigation': true,
      'byCrop': {
        'paddy': row('paddy', 10000, 800),
        'banana': row('banana', 9000, 500)
      },
      'planting': {
        'state': 'Kerala',
        'district': 'Palakkad',
        'month': month,
        'concentrated': ['paddy'],
        'repeated': ['paddy']
      }
    })))));
    final state = key.currentState!;
    expect(state.suggestedCrop, 'paddy');
    expect(state.summaryForHome, contains('₹10800'));
    expect(state.summaryForHome, contains('₹280 loss'));
    expect(state.summaryForHome, contains('Also check banana'));
    expect(state.summaryForHome, contains('two months'));
    expect(state.alternative, contains('₹500 left'));
    expect(find.textContaining('₹280 loss'), findsOneWidget);
    expect(find.textContaining('₹10800'), findsOneWidget);
  });

  test('today uses the selected field again after switching plots', () {
    var planted = 'Paddy';
    final d = PlotDialogue(
        () => (
              planted: planted,
              suggested: null,
              summary: '$planted today',
              rain: null,
              price: null,
              reason: null
            ),
        true);
    expect(d.answer('ഇന്ന് എന്ത് ചെയ്യണം?'), 'Paddy today');
    planted = 'Banana';
    expect(d.answer('innu entha cheyyanam'), 'Banana today');
  });

  testWidgets(
      'paused voice offers a direct question without a working microphone',
      (tester) async {
    String? asked;
    await tester.pumpWidget(MaterialApp(
        home: FarmVoice(
            ml: true,
            phase: VoicePhase.paused,
            caption: '',
            place: 'Palakkad',
            toggle: () {},
            close: () {},
            chat: () {},
            quickQuestion: (q) => asked = q)));
    await tester.ensureVisible(find.text('വില'));
    await tester.tap(find.text('വില'));
    expect(asked, 'ഇന്നത്തെ വില');
    expect(tester.takeException(), isNull);
  });
}
