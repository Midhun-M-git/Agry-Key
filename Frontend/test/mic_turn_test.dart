import 'package:agrikey/services/mic_turn.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:speech_to_text/speech_to_text.dart';

void main() {
  testWidgets('late recognizer events cannot close the next mic',
      (tester) async {
    final speech = SpeechToText();
    final first = MicTurn(), second = MicTurn();
    var ended = 0;
    first.bind(speech, (_) => ended++);
    final old = speech.statusListener!;
    old('notListening');
    second.bind(speech, (_) => ended++);
    old('done');
    await tester.pump(const Duration(seconds: 1));
    expect(ended, 0);
    second.sound(10);
    expect(MicTurn.level.value, greaterThan(0));
    speech.statusListener!('done');
    await tester.pump(const Duration(seconds: 1));
    expect(ended, 1);
    expect(MicTurn.level.value, 0);
  });

  testWidgets('final words win over early silence', (tester) async {
    final speech = SpeechToText();
    final turn = MicTurn();
    turn.bind(speech, (_) => fail('duplicate completion'));
    speech.statusListener!('notListening');
    await tester.pump(const Duration(milliseconds: 350));
    expect(turn.active, isTrue);
    turn.close();
    await tester.pump(const Duration(seconds: 1));
    expect(speech.errorListener, isNull);
  });
}
