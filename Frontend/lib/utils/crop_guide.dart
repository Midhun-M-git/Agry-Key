import 'crop_brief.dart';

class CropGuideItem {
  final String name;
  final CropBrief? brief;
  final String check;
  final String? history;
  const CropGuideItem(this.name, this.brief, this.check, [this.history]);
}

/// Snapshot of the cards on one plot. Never infer a price for an unpriced crop.
class CropGuide {
  final List<CropGuideItem> items;
  final bool ml;
  int index;
  CropGuide(List<CropGuideItem> cards, this.ml, this.index)
      : items = List.unmodifiable(cards);
  CropGuideItem get current => items[index];
  String t(String en, String mal) => ml ? mal : en;
  String get help => [
        if (current.brief != null)
          t('Say cost or why.', 'ചെലവ്, അല്ലെങ്കിൽ എന്തുകൊണ്ട് എന്ന് പറയൂ.'),
        if (items.length > 1)
          t('Say next crop to hear another.',
              'വേറെ വിള കേൾക്കാൻ അടുത്ത വിള എന്ന് പറയൂ.'),
        t('Say repeat, or go back.',
            'വീണ്ടും, അല്ലെങ്കിൽ തിരിച്ചു പോകൂ എന്ന് പറയാം.')
      ].join(' ');

  String get summary {
    final b = current.brief;
    if (b == null) {
      if (current.history != null) {
        return "${current.name}. ${current.check} ${current.history}";
      }
      return t(
          '${current.name}. ${current.check} I cannot estimate profit reliably yet.',
          '${current.name}. ${current.check} ലാഭം കണക്കാക്കാൻ വിവരം പോരാ.');
    }
    final s = b.scenario;
    final amount = b.money(b.earnings.abs());
    final outcome = b.earnings < 0
        ? t('a loss of $amount', '$amount നഷ്ടം')
        : t('$amount left', '$amount മിച്ചം');
    return [
      if (s != null && !s.ready)
        t('For planning only.', 'ഇത് ഒരു ഏകദേശ കണക്ക് മാത്രം.'),
      t('${b.name}. You may have $outcome after costs.',
          '${b.name}. ചെലവ് കഴിഞ്ഞ് ഏകദേശം $outcome വരാം.'),
      b.caution,
      if (s != null && (!s.ready || s.temperatureRisk)) b.why,
    ].join(' ');
  }

  static String clean(String q) =>
      q.trim().toLowerCase().replaceFirst(RegExp(r'[.!?]+$'), '');
  static bool opens(String q) => const {
        'read screen',
        'read this',
        'read my results',
        'my crops',
        'crop suggestion',
        'best crop',
        'what should i grow',
        'what can i plant',
        'what should i plant',
        'which crop is best',
        'how much will i earn',
        'profit',
        'cost',
        'next crop',
        'what is my profit',
        'വായിക്കൂ',
        'വായിച്ചു തരൂ',
        'വിള നിർദേശം',
        'വിള നിർദ്ദേശം',
        'എന്ത് നടണം',
        'എന്തു നടണം',
        'എന്ത് കൃഷി ചെയ്യണം',
        'ഏത് വിള',
        'എത്ര കിട്ടും',
        'എത്ര ലാഭം കിട്ടും',
        'ലാഭം',
        'ചെലവ്',
        'അടുത്ത വിള'
      }.contains(clean(q));

  String? answer(String question, String last) {
    final q = clean(question);
    if (const {
      'repeat',
      'repeat that',
      'say that again',
      'again',
      'വീണ്ടും',
      'ഒന്നുകൂടി',
      'വീണ്ടും പറയൂ'
    }.contains(q)) {
      return last;
    }
    if (const {'help', 'സഹായം', 'എന്ത് പറയണം'}.contains(q)) return help;
    if (const {
      'next',
      'next crop',
      'another crop',
      'other crop',
      'previous crop',
      'അടുത്തത്',
      'അടുത്ത വിള',
      'വേറെ വിള',
      'മറ്റൊരു വിള',
      'മുമ്പത്തെ വിള'
    }.contains(q)) {
      if (items.length == 1) {
        return t('I have only one option for this plot.',
            'ഈ സ്ഥലത്തിന് ഇപ്പോൾ ഒരു വിളയുടെ വിവരം മാത്രമേയുള്ളൂ.');
      }
      final delta = q == 'previous crop' || q == 'മുമ്പത്തെ വിള' ? -1 : 1;
      index = (index + delta) % items.length;
      return '$summary $help';
    }
    if (const {'cost', 'costs', 'ചിലവ്', 'ചെലവ്', 'എത്ര ചെലവാകും'}
        .contains(q)) {
      return current.brief?.reply('cost') ?? summary;
    }
    if (const {'why', 'എന്തുകൊണ്ട്', 'എന്തിന്'}.contains(q)) {
      return current.brief?.why ?? summary;
    }
    if (opens(q)) return '$summary $help';
    // Improving the farm is a request for advice, not a crop estimate.
    if (RegExp(r'ലാഭം|profit|labham').hasMatch(q) &&
        RegExp(r'എങ്ങനെ|വഴി|improve|increase|vazhi').hasMatch(q)) {
      return null;
    }
    // A new subject must reach chat, even if this crop lacks a price.
    if (current.brief == null &&
        RegExp(r'profit|earnings|income|how much|ലാഭം|വരുമാനം|കിട്ടും')
            .hasMatch(q)) {
      return summary;
    }
    return null;
  }
}
