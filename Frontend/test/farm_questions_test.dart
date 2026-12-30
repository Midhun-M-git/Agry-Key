import 'package:agrikey/utils/farm_questions.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('nearby alternatives recover a single read-only topic', () {
    expect(FarmQuestions.recover('will it rein', ['will it rain']),
        'will it rain');
    expect(
        FarmQuestions.recover('mazha varumo', ['mazha undo']), 'mazha varumo');
    expect(
        FarmQuestions.recover('will it rein', ['will it rain', 'price today']),
        'will it rein');
    for (final original in [
      'stop',
      'sell 30 kg',
      'yes',
      'ആയിരം',
      'price 20',
      'price ൨൦',
      'no rain today',
      'open orders'
    ]) {
      expect(FarmQuestions.recover(original, ['price today']), original);
    }
  });
  test(
      'local question matching avoids substitutions for named crops and amounts',
      () {
    for (final phrase in [
      'മഴ വരുമോ?',
      'mazha indavo',
      'बारिश होगी क्या?',
      'மழை வருமா',
      'ಮಳೆ ಬರುತ್ತಾ',
      'বৃষ্টি হবে'
    ]) {
      expect(FarmQuestions.intent(phrase), 'will it rain');
    }
    expect(FarmQuestions.intent('price today for ginger'), isNull);
    expect(FarmQuestions.intent('what will i earn for 20 kg'), isNull);
  });
}
