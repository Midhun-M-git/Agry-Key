import 'crop_scenario.dart';

/// Snapshot shared by the dashboard and the voice conversation.
class CropBrief {
  final String name;
  final bool ml, leading;
  final CropScenario? scenario;
  final num cost, earnings;
  final Map<String, num> alternatives;
  const CropBrief(
      {required this.name,
      required this.ml,
      required this.leading,
      required this.cost,
      required this.earnings,
      this.alternatives = const {},
      this.scenario});

  String t(String en, String malayalam) => ml ? malayalam : en;
  String money(num amount) {
    final digits = amount.abs().round().toString();
    var result = digits;
    if (digits.length > 3) {
      var i = digits.length - 3;
      result = digits.substring(i);
      while (i > 0) {
        final start = i > 1 ? i - 2 : 0;
        result = '${digits.substring(start, i)},$result';
        i = start;
      }
    }
    return '${amount < 0 ? "−" : ""}₹$result';
  }

  String get label => earnings < 0
      ? t('Possible loss', 'സാധ്യതയുള്ള നഷ്ടം')
      : scenario == null
          ? t('Estimated net profit', 'പ്രതീക്ഷിക്കുന്ന അറ്റലാഭം')
          : t('After cultivation costs', 'കൃഷിച്ചെലവ് കഴിഞ്ഞ്');
  String get caution => scenario == null
      ? t('Estimate for one harvest', 'ഒരു വിളവെടുപ്പിന്റെ ഏകദേശ കണക്ക്')
      : t('Before extra transport, family labour and interest.',
          'അധിക യാത്രച്ചെലവ്, കുടുംബാധ്വാനം, പലിശ എന്നിവ കുറയ്ക്കണം.');
  String get intro => '$name. $label ${money(earnings.abs())}. $caution';
  String get why {
    final s = scenario;
    if (s == null) {
      return t('Based on the verified yield, price and cost estimates.',
          'വിളവ്, വില, ചെലവ് എന്നിവയുടെ കണക്കനുസരിച്ച്.');
    }
    if (!s.canCompare) {
      return t('Check soil and weather first.',
          'ആദ്യം മണ്ണും കാലാവസ്ഥയും പരിശോധിക്കുക.');
    }
    return t(
        'Planting season, soil pH ${s.ph} and ${s.temp}°C suit $name. Confirm water and drainage.',
        'നടീൽ സമയം, മണ്ണിന്റെ pH ${s.ph}, ${s.temp}°C താപനില എന്നിവ യോജിക്കുന്നു. വെള്ളവും നീർവാർച്ചയും ഉറപ്പാക്കണം.');
  }

  List<String> get prompts => [
        t('Profit', 'ലാഭം'),
        t('Cost', 'ചെലവ്'),
        t('Why this crop?', 'എന്തുകൊണ്ട്?'),
        if (scenario != null) ...[
          t('Compare', 'താരതമ്യം'),
          t('Price drop', 'വില കുറഞ്ഞാൽ'),
          t('Fertilizer', 'വളം'),
          t('Yield', 'വിളവ്')
        ]
      ];
  String? reply(String question) {
    final q = question.trim().toLowerCase();
    bool has(List<String> words) => words.any(q.contains);
    final s = scenario;
    if (s != null &&
        has(['compare', 'താരതമ്യം', 'other crops', 'മറ്റ് വിളകൾ'])) {
      if (alternatives.isEmpty) {
        return t(
            'No second crop has enough matching field and price data to compare.',
            'താരതമ്യം ചെയ്യാൻ മറ്റൊരു വിളയുടെ വിലയും കൃഷിവിവരങ്ങളും ലഭ്യമല്ല.');
      }
      final next = alternatives.entries.first;
      return t(
          'After cultivation costs, $name ${money(earnings)}, ${next.key} ${money(next.value)}.',
          'കൃഷിച്ചെലവ് കഴിഞ്ഞ് $name ${money(earnings)}, ${next.key} ${money(next.value)}.');
    }
    if (has([
      'another',
      'instead',
      'other crop',
      'alternative',
      'വേറെ',
      'മറ്റു',
      'മറ്റൊരു'
    ])) {
      return null;
    }
    if (has(['transport', 'driver', 'petrol', 'യാത്ര', 'ഡ്രൈവർ', 'പെട്രോൾ'])) {
      return t(
          'Open the trip calculator under Details. Enter distance, trips, mileage, petrol and driver charges.',
          'വിശദാംശങ്ങളിൽ യാത്രച്ചെലവ് കണക്കാക്കാം. ദൂരം, യാത്രകൾ, മൈലേജ്, പെട്രോൾ വില, ഡ്രൈവർ കൂലി എന്നിവ നൽകുക.');
    }
    if (s != null) {
      final kgPrice = RegExp(
              r'(?:₹ *)?([0-9]+(?:[.][0-9]+)?) *(?:rupees? |രൂപ )?(?:per kg|/kg|a kilo|per kilo|കിലോയ്ക്ക്)')
          .firstMatch(q);
      if (kgPrice != null && !has(['drop', 'fall', 'less', 'കുറഞ്ഞ'])) {
        final rate = double.parse(kgPrice[1]!);
        final gross = s.saleKg * rate;
        if (!gross.isFinite) return null;
        final balance = gross.round() - cost;
        return t(
            'At ₹$rate per kg, ${balance < 0 ? "loss" : "balance"} after cultivation is ${money(balance.abs())}.',
            'കിലോയ്ക്ക് ₹$rate കിട്ടിയാൽ കൃഷിച്ചെലവ് കഴിഞ്ഞ് ${money(balance.abs())} ${balance < 0 ? "നഷ്ടം" : "മിച്ചം"}.');
      }
      if (has(['fertili', 'manure', 'വളം', 'വളത്തി'])) {
        return t(
            'Allow about ${money(s.fertilizer)} within cultivation costs. Check the dose with a soil test.',
            'കൃഷിച്ചെലവിൽ വളത്തിന് ഏകദേശം ${money(s.fertilizer)} ഉൾപ്പെടും. അളവ് മണ്ണ് പരിശോധിച്ച് തീരുമാനിക്കുക.');
      }
      if (has(['yield', 'harvest', 'വിളവ്', 'വിളവെടു'])) {
        return t(
            'About ${s.saleKg.round()} kg for sale from ${s.acres.toStringAsFixed(2)} acres.',
            '${s.acres.toStringAsFixed(2)} ഏക്കറിൽ നിന്ന് ഏകദേശം ${s.saleKg.round()} കിലോ വിൽക്കാം.');
      }
      if (has(['drop', 'fall', 'lower', 'കുറഞ്ഞ', 'ഇടിഞ്ഞ'])) {
        final match = RegExp(r'([0-9]+(?:[.][0-9]+)?) *(?:%|percent|ശതമാനം)')
            .firstMatch(q);
        if (match == null && RegExp(r'[0-9]').hasMatch(q)) return null;
        final percent = match == null ? 20 : num.parse(match[1]!);
        if (percent > 100) return null;
        final left =
            (s.saleKg * s.quote.price * (1 - percent / 100)).round() - cost;
        return t(
            'If price falls $percent%, ${left < 0 ? "loss" : "balance"} after cultivation is ${money(left.abs())}.',
            'വില $percent% കുറഞ്ഞാൽ കൃഷിച്ചെലവ് കഴിഞ്ഞ് ${money(left.abs())} ${left < 0 ? "നഷ്ടം" : "മിച്ചം"}.');
      }
      if (has(['price', 'വില', 'break even'])) {
        return t(
            'Local price ₹${s.quote.price} per kg. You need ₹${s.breakEven.toStringAsFixed(2)} per kg to cover cultivation.',
            'കിലോയ്ക്ക് നാട്ടിലെ വില ₹${s.quote.price}. കൃഷിച്ചെലവ് കിട്ടാൻ ₹${s.breakEven.toStringAsFixed(2)} വേണം.');
      }
    }
    if (has(['why', 'എന്തുകൊണ്ട്', 'എന്ത് കൊണ്ട്'])) return why;
    if (has(['cost', 'expense', 'spend', 'ചെലവ്', 'ചിലവ്'])) {
      return t('$name costs about ${money(cost)} to grow on this plot.',
          'ഈ സ്ഥലത്ത് $name കൃഷി ചെയ്യാൻ ഏകദേശം ${money(cost)} വേണം.');
    }
    if (has(['earn', 'profit', 'income', 'make', 'ലാഭ', 'കിട്ടും', 'വരുമാന'])) {
      return intro;
    }
    return null;
  }
}
