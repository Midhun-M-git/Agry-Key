import 'indic_digits.dart';
import 'spoken_amount.dart';
import 'plot_dialogue.dart';

/// One private conversation, same lot, two quotes. Money stays in paise.
/// Explicit rate units trigger a quantity question instead of requiring
/// the farmer to multiply the price by the sale quantity.
class BuyerComparison {
  final bool ml;
  BuyerComparison(this.ml);
  String t(String en, String mal) => ml ? mal : en;
  bool active = false;
  bool get choosingUnit => active && _values.isEmpty && _unit == null;
  static const _compareUnits = {
    'compare per kilo': 'kg',
    'compare per kg': 'kg',
    'compare fish': 'kg',
    'കിലോ വില താരതമ്യം ചെയ്യൂ': 'kg',
    'മീൻ വില താരതമ്യം ചെയ്യൂ': 'kg',
    'compare milk': 'litre',
    'compare milk prices': 'litre',
    'പാൽ വില താരതമ്യം ചെയ്യൂ': 'litre',
    'പാലിന്റെ വില താരതമ്യം ചെയ്യൂ': 'litre',
    'compare eggs': 'egg',
    'compare egg prices': 'egg',
    'മുട്ട വില താരതമ്യം ചെയ്യൂ': 'egg',
    'മുട്ടയുടെ വില താരതമ്യം ചെയ്യൂ': 'egg',
  };
  String? _unit;
  int? _quantity;
  final _values = <int>[];

  void clear() {
    active = false;
    _values.clear();
    _unit = null;
    _quantity = null;
  }

  static const _starts = {
    'compare offers',
    'compare buyers',
    'which buyer pays more',
    'ആരാണ് കൂടുതൽ തരുന്നത്',
    'വില താരതമ്യം ചെയ്യൂ',
    'വില താരതമ്യം ചെയ്യാം',
    'vila tharathamyam cheyyam',
    'which offer is better',
    'ആർക്ക് വിൽക്കണം',
    'ആർക്കു വിൽക്കണം',
    'aarkku vilkkanam'
  };
  static const _units = {
    'kg': 'kg',
    'kilo': 'kg',
    'kilos': 'kg',
    'kilogram': 'kg',
    'kilograms': 'kg',
    'കിലോ': 'kg',
    'കിലോയ്ക്ക്': 'kg',
    'കിലോക്ക്': 'kg',
    'litre': 'litre',
    'litres': 'litre',
    'liter': 'litre',
    'liters': 'litre',
    'l': 'litre',
    'ലിറ്റർ': 'litre',
    'ലിറ്ററിന്': 'litre',
    'egg': 'egg',
    'eggs': 'egg',
    'മുട്ട': 'egg',
    'മുട്ടയ്ക്ക്': 'egg',
  };
  static final _rate = RegExp(
      r'^(?:₹\s*)?(\d+(?:\.\d{1,2})?)\s*(?:rupees?|രൂപ|rupa)?\s*(?:/|a |per |ഒരു )\s*([^\s]+)$');
  static final _unitFirst = RegExp(
      r'^(?:ഒരു |per )?(\S+) (?:₹\s*)?(\d+(?:\.\d{1,2})?)\s*(?:rupees?|രൂപ|rupa)?$');
  static final _amount = RegExp(
      r'^(?:₹\s*)?(\d+|\d{1,3}(?:,\d{2})*,\d{3})(?:\.(\d{1,2}))?\s*(?:rupees?|രൂപ|rupa)?$');

  String _money(int n) {
    final a = n.abs();
    final value = a % 100 == 0
        ? '${a ~/ 100}'
        : '${a ~/ 100}.${(a % 100).toString().padLeft(2, "0")}';
    return n < 0 ? '-$value' : value;
  }

  String get _label => switch (_unit) {
        'kg' => t('kg', 'കിലോ'),
        'litre' => t('litres', 'ലിറ്റർ'),
        _ => t('eggs', 'മുട്ട')
      };
  String get _per => switch (_unit) {
        'kg' => t('per kilo', 'കിലോയ്ക്ക്'),
        'litre' => t('per litre', 'ലിറ്ററിന്'),
        _ => t('per egg', 'മുട്ടയ്ക്ക്')
      };
  String get prompt {
    if (_values.isEmpty) {
      if (_unit != null) {
        return t('How many rupees $_per does the first buyer offer?',
            'ആദ്യ വാങ്ങുന്നയാൾ $_per എത്ര രൂപ തരും?');
      }
      return t(
          'What is the first offer? Say the total in rupees, or a rate like “30 per kilo”.',
          'ആദ്യ വാങ്ങുന്നയാൾ എത്ര തരും? ആകെ തുക പറയൂ. അല്ലെങ്കിൽ കിലോയ്ക്ക് മുപ്പത് രൂപ എന്ന പോലെ വില പറയൂ.');
    }
    if (_unit != null && _quantity == null) {
      return t(
          '${_money(_values.first)} rupees $_per. How many $_label in total? Say a whole number.',
          '$_per ${_money(_values.first)} രൂപ. ആകെ എത്ര $_label? പൂർണ്ണ സംഖ്യ പറയൂ.');
    }
    if (_values.length == 2) {
      return _unit == null
          ? t('For the same lot, how many rupees will the second buyer pay in total?',
              'അതേ അളവിന് രണ്ടാമത്തെ വാങ്ങുന്നയാൾ ആകെ എത്ര രൂപ തരും?')
          : t('For the same grade, what is the second offer in rupees $_per?',
              'അതേ ഗുണത്തിന് രണ്ടാമത്തെയാൾ $_per എത്ര രൂപ തരും?');
    }
    final gross = _money(_values.last * (_quantity ?? 1));
    return t(
        'Total $gross rupees. How much for transport and deductions together for this whole lot? Say zero if none.',
        'ആകെ $gross രൂപ. ഈ മുഴുവൻ അളവിന് വണ്ടിക്കൂലിയും കിഴിവുകളും കൂടി എത്ര രൂപ? ഇല്ലെങ്കിൽ പൂജ്യം പറയൂ.');
  }

  String? reply(String input) {
    var text = normalizeIndicDigits(input.trim().toLowerCase())
        .replaceFirst(RegExp(r'[?!.।]+$'), '')
        .replaceAll(RegExp(r'\s+'), ' ')
        .trim();
    if (_starts.contains(text) || _compareUnits.containsKey(text)) {
      clear();
      _unit = _compareUnits[text];
      active = true;
      return prompt;
    }
    if (!active) return null;
    if (const {'cancel', 'stop', 'വേണ്ട', 'നിർത്തൂ', 'cancel comparison'}
        .contains(text)) {
      clear();
      return t('Comparison cleared.', 'താരതമ്യം നിർത്തി.');
    }
    if (const {'repeat', 'again', 'വീണ്ടും'}.contains(text)) return prompt;
    text = SpokenAmount.normalize(text);
    if (_values.isNotEmpty && _unit != null && _quantity == null) {
      final m = RegExp(r'^(\d+|\d{1,3}(?:,\d{2})*,\d{3})\s*([^\d\s.,]+)?$')
          .firstMatch(text);
      if (m == null || (m[2] != null && _units[m[2]] != _unit)) return prompt;
      final n = int.tryParse(m[1]!.replaceAll(',', ''));
      if (n == null || n < 1 || n > 10000000) return prompt;
      _quantity = n;
      return prompt;
    }
    // Normalize a complete spoken number only when its unit is unambiguous.
    if (!RegExp(r'\d').hasMatch(text)) {
      final split =
          RegExp(r'^(കിലോയ്ക്ക്|കിലോക്ക്|ലിറ്ററിന്|മുട്ടയ്ക്ക്) (.+)$')
              .firstMatch(text);
      final end = RegExp(r'^(.+?) (?:per |a )(kg|kilo|litre|liter|egg)$')
          .firstMatch(text);
      final words = split?[2] ?? end?[1] ?? text;
      final n = PlotDialogue.spokenPrice(words);
      if (n != null) {
        final measure = split?[1] ?? end?[2];
        text = measure == null
            ? n.toInt().toString()
            : '${n.toInt()} per $measure';
      }
    }
    final rate = _rate.firstMatch(text);
    final front = _amount.hasMatch(text) ? null : _unitFirst.firstMatch(text);
    final unitText = rate?[2] ?? front?[1];
    final unit = _units[unitText];
    final offer = _values.length.isEven;
    if (unitText != null &&
        (unit == null ||
            !offer ||
            ((_unit != null || _values.isNotEmpty) && unit != _unit))) {
      return prompt;
    }
    final raw = rate?[1] ?? front?[2] ?? text;
    final m = _amount.firstMatch(
        const {'zero', 'പൂജ്യം', 'poojyam', 'none', 'ഇല്ല'}.contains(raw)
            ? '0'
            : raw);
    if (m == null) return prompt;
    final whole = int.tryParse(m[1]!.replaceAll(',', ''));
    if (whole == null || whole > 1000000000) return prompt;
    final paise = whole * 100 + int.parse((m[2] ?? '').padRight(2, '0'));
    if (offer &&
        (paise == 0 || ((_unit != null || unit != null) && paise > 10000000))) {
      return prompt;
    }
    if (_values.isEmpty) _unit ??= unit;
    _values.add(paise);
    if (_values.length < 4) return prompt;
    final n = _quantity ?? 1;
    final first = _values[0] * n - _values[1],
        second = _values[2] * n - _values[3];
    final label = _quantity == null ? '' : '$n $_label. ';
    clear();
    final diff = _money((first - second).abs());
    final best = first <= 0 && second <= 0
        ? t('Neither leaves money after selling costs. Ask for another offer.',
            'വിൽപ്പനച്ചെലവ് കഴിഞ്ഞാൽ രണ്ടിലും തുക ബാക്കിയില്ല. വേറെ വില ചോദിക്കൂ.')
        : first == second
            ? t('Both are equal.', 'രണ്ടും തുല്യമാണ്.')
            : first > second
                ? t('The first pays $diff rupees more.',
                    'ആദ്യത്തേതിൽ $diff രൂപ കൂടുതൽ കിട്ടും.')
                : t('The second pays $diff rupees more.',
                    'രണ്ടാമത്തേതിൽ $diff രൂപ കൂടുതൽ കിട്ടും.');
    final a = _money(first), b = _money(second);
    return label +
        t('$best After selling costs, the first leaves $a rupees and the second $b rupees. Production costs still need to come off.',
            '$best വിൽപ്പനച്ചെലവ് കഴിഞ്ഞ് ആദ്യത്തേതിൽ $a രൂപയും രണ്ടാമത്തേതിൽ $b രൂപയും ബാക്കി. കൃഷിച്ചെലവ് കൂടി കുറയ്ക്കണം.');
  }
}
