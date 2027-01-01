import 'indic_digits.dart';
import 'extra_income.dart';
import 'spoken_amount.dart';
import 'crop_guide.dart';

class PlotBudget {
  final bool ml;
  PlotBudget(this.ml);
  final _values = <int>[];
  bool active = false;
  ExtraIdea? _extra;
  ExtraKind? get extraKind => _extra?.kind;
  String t(String en, String mal) => ml ? mal : en;
  void clear() {
    active = false;
    _extra = null;
    _values.clear();
  }

  static final _amount = RegExp(
      r'^(₹\s*)?(\d+|\d{1,3}(?:,\d{2})*,\d{3})(?:\.(\d{1,2}))?\s*(kg|kilos?|kilograms?|കിലോ|രൂപ|rupees?)?[.!]?$');

  // Only add explicitly separated rupee amounts. Never infer costs by
  // extracting arbitrary numbers from a sentence or mixing in quantities.
  String? _batchCost(String raw) {
    final parts = raw.split(RegExp(r'\s*\+\s*|\s+(?:plus|പ്ലസ്|പിന്നെ)\s+'));
    if (parts.length == 1) return raw;
    if (parts.length > 12) return null;
    var sum = 0;
    for (final part in parts) {
      final m = _amount.firstMatch(SpokenAmount.normalize(part.trim()));
      if (m == null || !const {null, 'rupee', 'rupees', 'രൂപ'}.contains(m[4])) {
        return null;
      }
      final whole = int.tryParse(m[2]!.replaceAll(',', ''));
      if (whole == null || whole > 100000000) return null;
      sum += whole * 100 + int.parse((m[3] ?? '').padRight(2, '0'));
    }
    if (sum > 10000000000) return null;
    return money(sum);
  }

  static bool requested(String q) => const {
        'check profit',
        'calculate profit',
        'break even',
        'labham nokkam',
        'ലാഭം നോക്കാം',
        'ലാഭം കണക്കാക്കാം'
      }.contains(CropGuide.clean(q));
  String get prompt {
    final idea = _extra;
    if (idea != null) {
      if (_values.isEmpty) {
        return t(
            '${idea.name}. For one batch, how many extra rupees would you spend or give up including ${idea.costs}? You can say the amounts with “plus” between them.',
            '${idea.name}. ഒറ്റത്തവണയ്ക്ക് ${idea.costs} എന്നിവ ചേർത്ത് അധിക ചെലവും നഷ്ടവും എത്ര രൂപ വരും? തുകകൾ “പിന്നെ” എന്നു ചേർത്തു പറയാം.');
      }
      if (idea.byLeaf) {
        return _values.length == 1
            ? t('How many leaves will the buyer accept?',
                'വാങ്ങുന്നയാൾ എത്ര ഇല എടുക്കും?')
            : t('How many rupees per leaf?', 'ഒരു ഇലയ്ക്ക് എത്ര രൂപ തരും?');
      }
      final product = switch (idea.kind) {
        ExtraKind.riceFish => t('fish', 'മീൻ'),
        ExtraKind.straw => t('dry straw', 'ഉണങ്ങിയ വൈക്കോൽ'),
        ExtraKind.stems => t('fresh banana stem', 'പച്ച വാഴത്തടി'),
        ExtraKind.leaves => throw StateError('Leaves are priced by count'),
      };
      return _values.length == 1
          ? t('How many whole kilos of $product will the buyer accept?',
              'വാങ്ങുന്നയാൾ എത്ര കിലോ $product എടുക്കും?')
          : t('How many rupees per kilo of $product?',
              '$product കിലോയ്ക്ക് എത്ര രൂപ തരും?');
    }
    return switch (_values.length) {
      0 => t(
          'For one crop on this plot, what is the total cost in rupees including labour, land and selling costs?',
          'ഈ സ്ഥലത്തെ ഒരു വിളയ്ക്ക് കൂലി, സ്ഥലച്ചെലവ്, വിൽപ്പനച്ചെലവ് ഉൾപ്പെടെ ആകെ എത്ര രൂപ ചെലവാകും?'),
      1 => t('How many whole kilos can you sell from that harvest?',
          'ആ വിളവിൽ എത്ര കിലോ വിൽക്കാൻ കഴിയും?'),
      _ => t('How many rupees will the buyer pay per kilo?',
          'വാങ്ങുന്നയാൾ കിലോയ്ക്ക് എത്ര രൂപ തരും?')
    };
  }

  String start({ExtraIdea? extra}) {
    clear();
    if (extra?.blocked == true) {
      return '${extra!.action} ${t('Reliable water is unconfirmed.', 'ജലലഭ്യത ഉറപ്പായിട്ടില്ല.')}';
    }
    _extra = extra;
    active = true;
    return prompt;
  }

  String money(int p) => p % 100 == 0
      ? '${p ~/ 100}'
      : '${p ~/ 100}.${(p % 100).toString().padLeft(2, "0")}';

  String? reply(String words) {
    if (requested(words) && _extra == null) return start();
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
    final extra = _extra;
    if (extra != null && _values.isEmpty) {
      final cost = _batchCost(raw);
      if (cost == null) return prompt;
      raw = cost;
    }
    final leaves = extra?.byLeaf == true;
    if (leaves && _values.length == 1) {
      raw = raw.replaceFirst(RegExp(r'\s*(?:leaves|leaf|ഇലകൾ|ഇല)$'), '');
    }
    if (leaves && _values.length == 2) {
      raw = raw
          .replaceFirst(RegExp(r'^(?:ഒരു ഇലയ്ക്ക്|ഇലയ്ക്ക്|per leaf) '), '')
          .replaceFirst(RegExp(r' (?:per leaf|a leaf)$'), '');
    } else if (_values.length == 2) {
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
      if (extra != null) return prompt;
      clear();
      return null;
    }
    final kg = _values.length == 1;
    final m = _amount.firstMatch(input);
    if (m == null) return prompt;
    final unit = m[4];
    if (leaves && kg && unit != null) return prompt;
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
    if (n <= 0 && !(extra != null && _values.isEmpty && n == 0)) return prompt;
    _values.add(n);
    if (_values.length < 3) {
      final value = kg ? n.toString() : money(n);
      final label = kg
          ? (leaves ? t('leaves', 'ഇല') : t('kilos', 'കിലോ'))
          : t('rupees', 'രൂപ');
      return '$value $label. $prompt';
    }
    final cost = _values.first, kilos = _values[1];
    final minimum = money((cost + kilos - 1) ~/ kilos);
    final net = kilos * n - cost;
    final amount = money(net.abs()), price = money(n), expenses = money(cost);
    clear();
    if (extra != null) {
      final per =
          leaves ? t('per leaf', 'ഇലയ്ക്ക്') : t('per kilo', 'കിലോയ്ക്ക്');
      final units = leaves ? t('leaves', 'ഇല') : t('kg', 'കിലോ');
      // Stress a single batch. Round the reduced receipts down to paise.
      final lower = (kilos * n * 9) ~/ 10 - cost;
      String margin(int paise) => paise < 0
          ? t('₹${money(-paise)} loss', '₹${money(-paise)} നഷ്ടം')
          : paise == 0
              ? t('break even', 'ചെലവ് മാത്രം')
              : t('₹${money(paise)} extra', '₹${money(paise)} മിച്ചം');
      return [
        t('${extra.name}. $kilos $units at ₹$price, less ₹$expenses extra costs. ${margin(net)}.',
            '${extra.name}. $kilos $units, നിരക്ക് ₹$price. ₹$expenses ചെലവ് കഴിഞ്ഞ് ${margin(net)}.'),
        t('Break even at ₹$minimum $per. With 10% less sales income, ${margin(lower)}.',
            'ചെലവ് കിട്ടാൻ $per ₹$minimum വേണം. വിൽപ്പനത്തുക 10 ശതമാനം കുറഞ്ഞാൽ ${margin(lower)}.'),
        if (extra.kind == ExtraKind.riceFish)
          t('Planning only. Get the field checked before stocking.',
              'സാധ്യത മാത്രം. പാടം പരിശോധിപ്പിക്കും മുമ്പ് മീൻ വിടരുത്.')
        else if (net <= 0)
          t('Ask for a higher offer before spending.',
              'പണം ചെലവാക്കും മുമ്പ് കൂടുതൽ വില ചോദിക്കൂ.')
        else
          t('Confirm the order before spending.',
              'ചെലവാക്കും മുമ്പ് ഓർഡർ ഉറപ്പാക്കൂ.')
      ].join(' ');
    }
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
