import 'package:agrikey/core/app_theme.dart';
import 'package:agrikey/screens/chat_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets(
      'AppTheme.lightTheme allows green/dark AppBars to render white title and back icon',
      (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: AppTheme.lightTheme,
        home: Builder(
          builder: (context) => Scaffold(
            body: TextButton(
              onPressed: () {
                Navigator.push(
                  context,
                  MaterialPageRoute(
                    builder: (_) => const ChatScreen(),
                  ),
                );
              },
              child: const Text('Open'),
            ),
          ),
        ),
      ),
    );

    await tester.tap(find.text('Open'));
    await tester.pumpAndSettle();

    final titleText = tester.widget<Text>(find.text('Agry-Key AI'));
    final titleElement = tester.element(find.text('Agry-Key AI'));
    final effectiveTitleColor =
        titleText.style?.color ?? DefaultTextStyle.of(titleElement).style.color;
    expect(effectiveTitleColor, Colors.white);

    final backButtonElement = tester.element(find.byType(BackButton));
    final effectiveIconColor = IconTheme.of(backButtonElement).color;
    expect(effectiveIconColor, Colors.white);
  });

  testWidgets(
      'AppTheme.lightTheme keeps transparent AppBar foreground dark by default',
      (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: AppTheme.lightTheme,
        home: Scaffold(
          appBar: AppBar(title: const Text('Default')),
          body: const SizedBox.shrink(),
        ),
      ),
    );

    final titleElement = tester.element(find.text('Default'));
    expect(DefaultTextStyle.of(titleElement).style.color, Colors.black87);
  });
}
