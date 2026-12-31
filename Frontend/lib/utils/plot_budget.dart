import 'indic_digits.dart';
import 'spoken_amount.dart';
import 'crop_guide.dart';

class PlotBudget {
  final bool ml;
  PlotBudget(this.ml);
  final _values = <int>[];
  bool active = false;
  String t(String en, String mal) => ml ? mal : en;
  void clear() {
    active = false;
    _values.clear();
  }

  static bool requested(String q) => const {
        'check profit',
        'calculate profit',
        'break even',
        'labham nokkam',
        'ലാഭം നോക്കാം',
        'ലാഭം കണക്കാക്കാം'
      }.contains(CropGuide.clean(q));
  String get prompt => switch (_values.length) {
        0 => t(
            'For one crop on this plot, what is the total cost in rupees including labour, land and selling costs?',
            'ഈ സ്ഥലത്തെ ഒരു വിളയ്ക്ക് കൂലി, സ്ഥലച്ചെലവ്, വിൽപ്പനച്ചെലവ് ഉൾപ്പെടെ ആകെ എത്ര രൂപ ചെലവാകും?'),
        1 => t('How many whole kilos can you sell from that harvest?',
            'ആ വിളവിൽ എത്ര കിലോ വിൽക്കാൻ കഴിയും?'),
        _ => t('How many rupees will the buyer pay per kilo?',
            'വാങ്ങുന്നയാൾ കിലോയ്ക്ക് എത്ര രൂപ തരും?')
      };
  String start() {
    clear();
    active = true;
    return prompt;
  }

  String money(int p) => p % 100 == 0
      ? '${p ~/ 100}'
      : '${p ~/ 100}.${(p % 100).toString().padLeft(2, "0")}';

  String? reply(String words) {
    if (requested(words)) return start();
    if (!active) return null;
    final original = normalizeIndicDigits(words.trim().toLowerCase())
        .replaceFirst(RegExp(r'[.!?।]+$'), '');
    if (const {'repeat', 'again', 'വീണ്ടും', 'ഒന്നുകൂടി'}.contains(original)) {
      return prompt;
    }
    if (const {'cancel', 'വേണ്ട', 'നിർത്തൂ'}.contains(original)) {
      clear();
      return t('Calculation cleared.', 'കണക്ക് നിർത്തി.');
    }
    var raw = original;
    if (_values.length == 2) {
      raw = raw
          .replaceFirst(
              RegExp(r'^(?:ഒരു )?(?:കിലോയ്ക്ക്|കിലോക്ക്|per kg|per kilo) '), '')
          .replaceFirst(RegExp(r' (?:per |a )(?:kg|kilo|kilogram)$'), '');
    }
    final input = SpokenAmount.normalize(raw);
    if (!RegExp(r'\d').hasMatch(input)) {
      if (RegExp(
              r'rupee|രൂപ|കിലോ|किलो|रुपये|thousand|hundred|lakh|ആയിര|നൂറ|ലക്ഷ|\b(?:kg|kilos?|litres?)\b')
          .hasMatch(input)) {
        return prompt;
      }
      clear();
      return null;
    }
    final kg = _values.length == 1;
    final m = RegExp(
            r'^(₹\s*)?(\d+|\d{1,3}(?:,\d{2})*,\d{3})(?:\.(\d{1,2}))?\s*(kg|kilos?|kilograms?|കിലോ|രൂപ|rupees?)?[.!]?$')
        .firstMatch(input);
    if (m == null) return prompt;
    final unit = m[4];
    final whole = int.tryParse(m[2]!.replaceAll(',', ''));
    if (whole == null ||
        whole > (kg ? 10000000 : 100000000) ||
        (kg && (m[1] != null || m[3] != null)) ||
        (unit != null && kg != (unit.startsWith('k') || unit == 'കിലോ')) ||
        (_values.length == 2 && whole > 1000000)) {
      return prompt;
    }
    final n =
        kg ? whole : whole * 100 + int.parse((m[3] ?? '').padRight(2, '0'));
    if (n <= 0) return prompt;
    _values.add(n);
    if (_values.length < 3) {
      final value = kg ? n.toString() : money(n);
      final label = kg ? t('kilos', 'കിലോ') : t('rupees', 'രൂപ');
      return '$value $label. $prompt';
    }
    final cost = _values.first, kilos = _values[1];
    final minimum = money((cost + kilos - 1) ~/ kilos);
    final net = kilos * n - cost;
    final amount = money(net.abs()), price = money(n), expenses = money(cost);
    clear();
    final outcome = net < 0
        ? t('Estimated loss of $amount rupees. Ask another buyer for a quote.',
            '$amount രൂപ നഷ്ടം വരാം. മറ്റൊരു വാങ്ങുന്നയാളോടും വില ചോദിക്കൂ.')
        : net == 0
            ? t('This just covers costs.', 'ചെലവ് മാത്രം തിരികെ കിട്ടും.')
            : t('Estimated profit of $amount rupees. Confirm price and deductions before selling.',
                '$amount രൂപ ലാഭം കിട്ടാം. വിൽക്കും മുമ്പ് വിലയും കിഴിവുകളും ഉറപ്പാക്കൂ.');
    return t(
        'For $kilos kilos at $price rupees per kilo and $expenses rupees in costs, you need at least $minimum rupees per kilo to cover costs. $outcome',
        '$kilos കിലോ, കിലോയ്ക്ക് $price രൂപ, ആകെ ചെലവ് $expenses രൂപ. ചെലവ് കിട്ടാൻ കിലോയ്ക്ക് കുറഞ്ഞത് $minimum രൂപ വേണം. $outcome');
  }
}
