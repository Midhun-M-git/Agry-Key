import 'package:agrikey/utils/crop_guide.dart';
import 'package:agrikey/utils/crop_brief.dart';
import 'package:agrikey/services/tts_service.dart';
import 'package:agrikey/screens/ai_assistant_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  const cards = [
    CropGuideItem(
        'Banana',
        CropBrief(
            name: 'Banana',
            ml: false,
            leading: true,
            cost: 75000,
            earnings: 110000),
        ''),
    CropGuideItem('Paddy', null, 'Check soil.'),
    CropGuideItem(
        'Ginger',
        CropBrief(
            name: 'Ginger',
            ml: false,
            leading: false,
            cost: 45000,
            earnings: -15000),
        '')
  ];
  test('guide separates losses, missing prices and costs', () {
    final g = CropGuide(cards, false, 2);
    expect(g.summary, contains('loss of ₹15,000'));
    expect(g.answer('next crop', ''), contains('₹1,10,000'));
    expect(g.answer('cost', ''), contains('₹75,000'));
    expect(g.answer('next crop', ''), contains('Check soil.'));
    expect(g.answer('profit', ''), isNot(contains('₹')));
    expect(g.answer('repeat', 'last'), 'last');
    expect(CropGuide.opens('What should I grow?'), isTrue);
    expect(CropGuide.opens('open weather'), isFalse);
  });
  test('Malayalam commands work without price data', () {
    final g = CropGuide(const [
      CropGuideItem('നെല്ല്', null, ''),
      CropGuideItem('വാഴ', null, '')
    ], true, 0);
    expect(CropGuide.opens('എത്ര കിട്ടും?'), isTrue);
    expect(g.answer('അടുത്ത വിള', ''), contains('വാഴ'));
    expect(g.answer('ചെലവ്', ''), contains('വിവരം പോരാ'));
    expect(g.answer('വീണ്ടും', 'വാഴ'), 'വാഴ');
  });
  testWidgets('move from an unpriced crop to a loss and ask its cost',
      (tester) async {
    final muted = TTSService.isMuted;
    TTSService.isMuted = true;
    addTearDown(() => TTSService.isMuted = muted);
    await tester.pumpWidget(ProviderScope(
        child: MaterialApp(
            home: AIAssistantScreen(guide: CropGuide(cards, false, 1)))));
    expect(find.textContaining('Check soil.'), findsOneWidget);
    await tester.tap(find.text('Next crop'));
    await tester.pumpAndSettle();
    expect(find.textContaining('loss of ₹15,000'), findsOneWidget);
    await tester.enterText(find.byType(TextField), 'cost');
    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();
    expect(find.textContaining('₹45,000'), findsOneWidget);
  });
}
