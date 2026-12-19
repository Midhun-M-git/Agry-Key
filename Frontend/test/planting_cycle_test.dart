import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:agrikey/services/planting_cycle.dart';
import 'package:agrikey/widgets/planting_picker.dart';

void main() {
  test('Paddy aliases never count as a different planting', () {
    expect(sameCrop(' Rice ', 'paddy', 'Paddy'), isTrue);
    expect(sameCrop('നെല്ല്', 'rice', 'Rice'), isTrue);
    expect(sameCrop('Rice', 'banana', 'Banana'), isFalse);
    expect(sameCrop('', '', 'Banana'), isFalse);
  });

  test('A recommendation preview never becomes a planting', () async {
    SharedPreferences.setMockInitialValues({'plot_crop_id': 'banana'});
    final prefs = await SharedPreferences.getInstance();
    expect(plantedCrop(prefs, 'plot', null), isNull);
    expect(plantedCrop(prefs, 'plot', 'paddy'), 'paddy');
    await prefs.setBool('plot', true);
    expect(plantedCrop(prefs, 'plot', null), 'banana');
  });
  test(
      'Explicit planting survives refresh, final harvest overrides stale profile only on this plot',
      () async {
    SharedPreferences.setMockInitialValues({'plot': 'ginger'});
    final prefs = await SharedPreferences.getInstance();
    expect(plantedCrop(prefs, 'plot', 'paddy'), 'ginger');
    await prefs.setBool('plot', false);
    expect(plantedCrop(prefs, 'plot', 'paddy'), isNull);
    expect(plantedCrop(prefs, 'other', 'paddy'), 'paddy');
  });
  test('Advice and future plans are not declarations', () {
    expect(declaredPlanting('Should I plant rice?'), isNull);
    expect(declaredPlanting('I will plant rice'), isNull);
    expect(declaredPlanting('I have already planted ginger.'), 'ginger');
    expect(declaredPlanting('ഞാൻ നെല്ല് നട്ടു'), 'നെല്ല്');
  });
  testWidgets('Spoken planting requires confirmation and selects catalog ID',
      (tester) async {
    String? choice;
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: Builder(
                builder: (context) => TextButton(
                    onPressed: () async {
                      choice = await showModalBottomSheet<String>(
                          context: context,
                          builder: (_) => const PlantingPicker(
                              ml: false,
                              initial: 'Rice',
                              options: {'paddy': 'Rice'}));
                    },
                    child: const Text('I already planted'))))));
    expect(find.byType(TextFormField), findsNothing);
    await tester.tap(find.text('I already planted'));
    await tester.pumpAndSettle();
    expect(choice, isNull);
    await tester.tap(find.byType(ListTile));
    await tester.pumpAndSettle();
    expect(choice, 'paddy');
  });
}
