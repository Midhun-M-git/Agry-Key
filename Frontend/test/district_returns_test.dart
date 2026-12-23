import 'package:agrikey/utils/district_returns.dart';
import 'package:agrikey/utils/crop_guide.dart';
import 'package:agrikey/widgets/district_returns_card.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('Palakkad totals use full costs, retain losses and skip missing pairs',
      () {
    expect(palakkadReturns.length, 32);
    expect(palakkadReturns.map((r) => r.id).toSet().length, 17);
    expect(palakkadReturns.map((r) => (r.id, r.season)).toSet().length, 32);
    expect(
        palakkadReturns.singleWhere((r) => r.id == 'banana').net(2.07), 32210);
    expect(
        palakkadReturns
            .where((r) => r.id == 'bitter_gourd')
            .skip(1)
            .map((r) => r.net(2.07)),
        [207454, -63426]);
    expect(palakkadReturns.where((r) => r.id == 'tomato' && r.season == 1),
        isEmpty);
    expect(spokenHistory('groundnut', 2.07, false), isNull);
    final guide = CropGuide(
        [CropGuideItem('വാഴ', null, '', spokenHistory('banana', 2.07, true))],
        true,
        0);
    expect(guide.answer('ലാഭം', ''), contains('32210 രൂപ'));
    expect(guide.summary, contains('2023–24'));
  });
  test('scope and planting windows', () {
    final data = {
      'plot_id': 1,
      'plot_district': 'Palakkad',
      'plot_state': 'Kerala',
      'telemetry': {'area_acres': 2.07}
    };
    expect(palakkadArea(data), 2.07);
    for (final patch in [
      {'plot_id': null},
      {'plot_district': 'Wayanad'},
      {'cache_expired': true},
      {
        'telemetry': {'area_acres': double.nan}
      }
    ]) {
      expect(palakkadArea({...data, ...patch}), isNull);
    }
    expect(inKeralaWindow('bitter_gourd', 12), isTrue);
    expect(inKeralaWindow('pineapple', 12), isFalse);
    expect(inKeralaWindow('pineapple', 6), isTrue);
  });
  testWidgets('current and excluded crops stay out of the comparison',
      (tester) async {
    await tester.pumpWidget(const MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
                child: DistrictReturnsCard(
                    acres: 2.07,
                    ml: false,
                    month: 12,
                    current: 'Banana',
                    focus: 'banana',
                    excluded: {'cucumber': 'soil_ph'})))));
    expect(find.textContaining('KAU planting calendar'), findsOneWidget);
    await tester.tap(find.text('Compare 15 crops'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Banana'), findsNothing);
    expect(find.textContaining('Cucumber'), findsNothing);
    expect(find.textContaining('Loss ₹63426'), findsOneWidget);
    expect(find.textContaining('DES PDF'), findsNothing);
    final tile = find.textContaining('Loss ₹63426');
    await tester.ensureVisible(tile);
    await tester.pumpAndSettle();
    await tester.tap(tile);
    await tester.pumpAndSettle();
    expect(find.textContaining('DES PDF 231, 274'), findsOneWidget);
    expect(find.textContaining('DES PDF'), findsOneWidget);
  });
}
