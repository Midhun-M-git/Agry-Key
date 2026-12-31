import 'package:agrikey/utils/spoken_amount.dart';
import 'package:agrikey/utils/buyer_comparison.dart';
import 'package:agrikey/utils/plot_budget.dart';
import 'package:agrikey/utils/plot_dialogue.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('whole numbers preserve Indian place values and reject guesses', () {
    expect(
        SpokenAmount.whole(
            'one lakh twenty three thousand four hundred and fifty-six'),
        123456);
    expect(SpokenAmount.whole('ഒമ്പതിനായിരത്തി അഞ്ഞൂറ്'), 9500);
    expect(SpokenAmount.whole('दस हजार पांच सौ'), 10500);
    for (final s in [
      'one or two thousand',
      'two hundred hundred',
      'thirty to forty',
      'one thousand two thousand',
      'ten hundred',
      'one thousand zero',
      'minus five',
      'ten kg',
      '5 6',
      'പത്ത് അല്ലെങ്കിൽ ഇരുപത്'
    ]) {
      expect(SpokenAmount.whole(s), isNull, reason: s);
    }
    expect(PlotDialogue.spokenPrice('thirty-five rupees'), 35);
    expect(PlotDialogue.spokenPrice('പത്ത് കിലോ'), isNull);
  });
  test('Malayalam comparison uses spoken totals and fees', () {
    final buyer = BuyerComparison(true)..reply('compare offers');
    expect(buyer.reply('പതിനായിരം രൂപ'), contains('10000'));
    buyer.reply('ആയിരം രൂപ');
    expect(buyer.reply('ഒമ്പതിനായിരത്തി അഞ്ഞൂറ് രൂപ'), contains('9500'));
    expect(buyer.reply('നൂറ് രൂപ'), contains('400 രൂപ കൂടുതൽ'));
    expect(buyer.active, isFalse);
  });
  test('spoken units and budget flow work without entering digits', () {
    final b = PlotBudget(false)..start();
    expect(b.reply('two thousand rupees'), contains('2000'));
    expect(b.reply('one hundred rupees'), contains('whole kilos'));
    expect(b.reply('one hundred kilos'), contains('100 kilos'));
    expect(b.reply('twenty-five per kilo'), contains('profit of 500'));
    final ml = PlotBudget(true)..start();
    ml.reply('ആയിരം രൂപ');
    ml.reply('അമ്പത് കിലോ');
    expect(ml.reply('കിലോയ്ക്ക് മുപ്പത് രൂപ'), contains('500 രൂപ ലാഭം'));
    final hindi = PlotBudget(false)..start();
    hindi.reply('एक हजार रुपये');
    hindi.reply('पचास किलो');
    expect(hindi.reply('पच्चीस रुपये'), contains('profit of 250'));
  });
  test('wrong units and mixed numbers do not overwrite prior amounts', () {
    final b = BuyerComparison(false)..reply('compare per kilo');
    b.reply('thirty rupees');
    final prompt = b.prompt;
    expect(b.reply('one hundred rupees'), prompt);
    expect(b.reply('one to two thousand kilos'), prompt);
    expect(b.reply('one hundred kilos'), contains('3000'));
  });
}
