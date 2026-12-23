import 'package:agrikey/utils/plot_budget.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('break even rounds up and estimates loss', () {
    final b = PlotBudget(false)..start();
    b.reply('₹1,000');
    b.reply('30 kg');
    final s = b.reply('33.33')!;
    expect(s, contains('33.34'));
    expect(s, contains('loss of 0.10'));
    expect(b.active, isFalse);
  });
  test('invalid amounts and wrong units never advance', () {
    final b = PlotBudget(false)..start();
    for (final s in ['0', '-1', '2 kg', '2 and 3', '1,2', '3.141']) {
      expect(b.reply(s), b.prompt);
    }
    b.reply('100');
    for (final s in ['10 rupees', '0', '1.5 kg']) {
      expect(b.reply(s), contains('whole kilos'));
    }
    b.reply('5');
    expect(b.reply('20'), contains('just covers'));
  });
  test('Malayalam profit and topic change', () {
    final b = PlotBudget(true);
    b.reply('ലാഭം നോക്കാം');
    b.reply('൧൦൦൦ രൂപ');
    b.reply('൫൦ കിലോ');
    expect(b.reply('25.50'), contains('275 രൂപ ലാഭം'));
    b.start();
    expect(b.reply('weather'), isNull);
    expect(b.active, isFalse);
  });
}
