import 'farm_intent.dart';
import 'crop_scenario.dart';

/// Snapshot shared by the dashboard and the voice conversation.
class CropBrief {
  final String name;
  final bool ml, leading;
  final CropScenario? scenario;
  final num cost, earnings;
  final int? durationDays;
  final num? downside;
  final num? investment;
  final Map<String, num> alternatives;
  const CropBrief(
      {required this.name,
      required this.ml,
      required this.leading,
      required this.cost,
      required this.earnings,
      this.durationDays,
      this.downside,
      this.investment,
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
      ? cycleSummary
      : t('Before extra transport, family labour and interest.',
          'അധിക യാത്രച്ചെലവ്, കുടുംബാധ്വാനം, പലിശ എന്നിവ കുറയ്ക്കണം.');
  String get cycleSummary {
    final days = durationDays;
    final low = downside;
    return [
      if (days != null && days > 0)
        t('One crop cycle takes about $days days.',
            'ഒരു വിളക്കാലം ഏകദേശം $days ദിവസമാണ്.')
      else
        t('Cycle length unknown.', 'വിളക്കാലത്തിന്റെ ദൈർഘ്യം ലഭ്യമല്ല.'),
      if (low == null || !low.isFinite)
        t('Downside estimate unavailable.',
            'പ്രതികൂല സാഹചര്യത്തിലെ കണക്ക് ലഭ്യമല്ല.')
      else if (low.abs() < 0.5)
        t('In a weaker season you could just cover costs.',
            'പ്രതികൂല സാഹചര്യത്തിൽ ചെലവ് മാത്രം തിരികെ കിട്ടിയേക്കാം.')
      else if (low < 0)
        t('In a weaker season you could lose ${money(low.abs())}.',
            'പ്രതികൂല സാഹചര്യത്തിൽ ${money(low.abs())} നഷ്ടം വരാം.')
      else
        t('In a weaker season you might keep ${money(low)} after costs. This is not guaranteed.',
            'പ്രതികൂല സാഹചര്യത്തിൽ ചെലവ് കഴിഞ്ഞ് ${money(low)} മിച്ചം വന്നേക്കാം. ഇത് ഉറപ്പല്ല.')
    ].join(' ');
  }

  String get intro {
    final amount = money(earnings.abs());
    if (scenario == null) {
      return t(
          'For $name, I estimate a ${earnings < 0 ? "loss" : "profit"} of $amount this harvest. $caution Want to go over the costs?',
          '$name കൃഷിയിൽ ഇത്തവണ ഏകദേശം $amount ${earnings < 0 ? "നഷ്ടം" : "ലാഭം"} വരാം. $caution ചെലവ് നോക്കട്ടേ?');
    }
    final result = earnings < 0
        ? t('a loss of $amount', '$amount നഷ്ടം')
        : t('$amount left', '$amount മിച്ചം');
    return t(
        'For $name, you could have $result after cultivation. That’s before transport, family labour and interest. Shall we include your extra costs?',
        '$name കൃഷിയിൽ ചെലവ് കഴിഞ്ഞ് ഏകദേശം $result വരാം. അധിക യാത്രച്ചെലവും വീട്ടുകാരുടെ പണിക്കൂലിയും പലിശയും ഇനിയും കുറയ്ക്കണം. അതും കൂടി നോക്കട്ടേ?');
  }

  String get why {
    final s = scenario;
    if (s == null) {
      return t('Based on the verified yield, price and cost estimates.',
          'വിളവ്, വില, ചെലവ് എന്നിവയുടെ കണക്കനുസരിച്ച്.');
    }
    if (s.temperatureRisk) {
      return t(
          'The forecast goes outside the temperature range for $name. Check planting dates before spending.',
          '$name കൃഷിക്ക് അനുയോജ്യമായ പരിധിക്ക് പുറത്താണ് ചില ദിവസങ്ങളിലെ താപനില. നടീൽ സമയം പരിശോധിക്കുക.');
    }
    if (s.historicalPreview) {
      return t(
          'Using ${s.district} yield from ${s.year}. Recheck soil, irrigation and weather before planting.',
          '${s.district} ജില്ലയിലെ ${s.year} വിളവാണ് ഉപയോഗിച്ചത്. നടുന്നതിന് മുമ്പ് മണ്ണും ജലസേചനവും കാലാവസ്ഥയും പരിശോധിക്കുക.');
    }
    final checks = [
      if (s.ph == null) t('soil pH', 'മണ്ണിന്റെ pH'),
      if (!s.soilMatches) t('soil type', 'മണ്ണിനം'),
      if (s.temp == null) t('temperature', 'താപനില'),
      if (s.irrigation == null) t('irrigation', 'ജലസേചനം'),
    ].join(', ');
    if (checks.isNotEmpty) {
      return t('Before planting $name, check $checks.',
          '$name നടുന്നതിന് മുമ്പ് $checks എന്നിവ പരിശോധിക്കുക.');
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

  /// A verified card has a fixed estimate, not a model for new inputs.
  /// Handle changed assumptions before generic profit or reply-style matching.
  String? fixedEstimateReply(String question) {
    if (scenario != null) return null;
    final q = question.trim().toLowerCase();
    bool has(List<String> words) => words.any(q.contains);
    if (RegExp(r'\b(budget|afford|cash|investment|upfront|capital|loan|borrow)\b')
            .hasMatch(q) ||
        has([
          'can i spend',
          'i have only',
          'ബജറ്റ്',
          'ബഡ്ജറ്റ്',
          'മുതൽമുടക്ക്',
          'കയ്യിൽ',
          'കൈയിൽ',
          'പണം',
          'വായ്പ'
        ])) {
      final amount = investment;
      return [
        if (amount != null && amount.isFinite && amount >= 0)
          t('Estimated cultivation investment for $name is ${money(amount)}.',
              '$name കൃഷിക്ക് ഏകദേശം ${money(amount)} മുതൽമുടക്ക് വേണം.')
        else
          t('I don’t have a separate cultivation investment estimate for $name.',
              '$name കൃഷിയുടെ മുതൽമുടക്ക് പ്രത്യേകം കണക്കാക്കിയിട്ടില്ല.'),
        t('Recorded costs for the whole cycle total ${money(cost)}, including selling costs. Check which bills are due before harvest.',
            'വിൽപ്പനച്ചെലവ് ഉൾപ്പെടെ ഒരു വിളക്കാലത്തെ രേഖപ്പെടുത്തിയ ആകെ ചെലവ് ${money(cost)} ആണ്. വിളവെടുപ്പിന് മുമ്പ് ഏതൊക്കെ തുക നൽകണമെന്ന് പരിശോധിക്കുക.')
      ].join(' ');
    }
    final moneyQuestion = has([
      'profit',
      'income',
      'earn',
      'cost',
      'expense',
      'balance',
      'take home',
      'return',
      'ലാഭ',
      'വരുമാന',
      'കിട്ടും',
      'മിച്ചം',
      'ചെലവ',
      'ചിലവ'
    ]);
    if (has([
          'price',
          'yield',
          'buyer offer',
          'break even',
          'breakeven',
          'extra cost',
          'additional cost',
          'വില',
          'വിളവ്',
          'വിളവു',
          'അധിക ചെലവ',
          'അധികച്ചെലവ'
        ]) ||
        (moneyQuestion &&
            (RegExp(r'[0-9൦-൯₹%]|\b(if|more|less|lower|higher|change|extra|additional|without|falls?|drops?|rises?)\b')
                    .hasMatch(q) ||
                has([
                  'കുറയ',
                  'കുറഞ്ഞ',
                  'കൂടിയ',
                  'കൂടുതൽ',
                  'അധിക',
                  'എങ്കിൽ',
                  'ആയാൽ'
                ])))) {
      return t(
          'I can’t recalculate profit for that change from this card. Multiply the quantity you can sell by the new unit price, then subtract all costs. Check Details and count transport only once.',
          'ഈ മാറ്റത്തിന് അനുസരിച്ചുള്ള ലാഭം ഈ കാർഡിൽ നിന്ന് കണക്കാക്കാൻ കഴിയില്ല. വിൽക്കാവുന്ന അളവിനെ യൂണിറ്റ് വില കൊണ്ട് ഗുണിച്ച് ആകെ ചെലവ് കുറയ്ക്കുക. വിശദാംശങ്ങൾ നോക്കി യാത്രാച്ചെലവ് ഒരിക്കൽ മാത്രം ഉൾപ്പെടുത്തുക.');
    }
    if (has(['loss', 'risk', 'downside', 'നഷ്ട', 'അപകടസാധ്യത'])) {
      return cycleSummary;
    }
    return null;
  }

  String? reply(String question) {
    final guarded = fixedEstimateReply(question);
    if (guarded != null) return guarded;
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
            'Local price ₹${s.quote.price} per kg. You need ₹${s.minimumBid()} per kg to cover cultivation.',
            'കിലോയ്ക്ക് നാട്ടിലെ വില ₹${s.quote.price}. കൃഷിച്ചെലവ് കിട്ടാൻ ₹${s.minimumBid()} വേണം.');
      }
    }
    if (has(['why', 'എന്തുകൊണ്ട്', 'എന്ത് കൊണ്ട്'])) return why;
    if (has(['cost', 'expense', 'spend', 'ചെലവ്', 'ചിലവ്'])) {
      if (s == null) {
        return t(
            'Recorded costs for $name total ${money(cost)} for one cycle, including selling costs.',
            '$name കൃഷിയിൽ വിൽപ്പനച്ചെലവ് ഉൾപ്പെടെ ഒരു വിളക്കാലത്തെ രേഖപ്പെടുത്തിയ ആകെ ചെലവ് ${money(cost)} ആണ്.');
      }
      return t('$name costs about ${money(cost)} to grow on this plot.',
          'ഈ സ്ഥലത്ത് $name കൃഷി ചെയ്യാൻ ഏകദേശം ${money(cost)} വേണം.');
    }
    if (has(['earn', 'profit', 'income', 'make', 'ലാഭ', 'കിട്ടും', 'വരുമാന'])) {
      return intro;
    }
    return null;
  }
}

enum _Input { extras, budget }

/// Personal what-if figures live only for the open conversation.
class FarmConversation {
  FarmConversation(this.brief);
  final CropBrief brief;
  _Input? _waiting;
  num _extras = 0;
  num? _budget;
  double? _price;
  bool _opening = true;
  bool _compareNext = false;
  bool _clarifying = false;
  num get _total => brief.cost + _extras;
  String _t(String en, String ml) => brief.t(en, ml);
  String _money(num n) => brief.money(n);

  String _balance(double price) {
    final s = brief.scenario!;
    final left = (price * s.saleKg).round() - _total;
    final cash = _money(left.abs());
    final rate = price.toStringAsFixed(2);
    return _t(
        'At ₹$rate a kilo, you’d ${left < 0 ? "lose $cash" : "have about $cash left"} after ${_money(_total)} in costs. Other unpaid costs still count.',
        'കിലോയ്ക്ക് ₹$rate കിട്ടിയാൽ ${_money(_total)} ചെലവ് കഴിഞ്ഞ് ഏകദേശം $cash ${left < 0 ? "നഷ്ടം" : "മിച്ചം"} വരാം. ബാക്കി ചെലവുണ്ടെങ്കിൽ അതും കുറയ്ക്കണം.');
  }

  /// Use the current offer and extras, even after a change of speaking style.
  String explainEstimate({required bool detailed}) {
    final s = brief.scenario;
    final price = _price ?? s?.quote.price;
    final result =
        price == null ? brief.earnings : (s!.saleKg * price).round() - _total;
    final amount = _money(result.abs());
    final balance = result < 0
        ? _t('a loss of $amount', '$amount നഷ്ടം')
        : _t('$amount left', '$amount മിച്ചം');
    return [
      if (s != null && !s.ready)
        _t('Planning estimate only.', 'ഇത് ഏകദേശ കണക്ക് മാത്രം.'),
      _t('${brief.name} could leave you with $balance.',
          '${brief.name} കൃഷിയിൽ ഏകദേശം $balance വരാം.'),
      if (detailed) ...[
        if (s != null)
          _t('I used about ${s.saleKg.round()} kilos at ₹${price!.toStringAsFixed(2)} a kilo.',
              'ഏകദേശം ${s.saleKg.round()} കിലോ, കിലോയ്ക്ക് ₹${price.toStringAsFixed(2)} വച്ച് കണക്കാക്കി.'),
        _t('From ${_money(result + _total)} in sales, I deducted ${_money(_total)} in costs.',
            'വിൽപ്പനയിൽ കിട്ടുന്ന ${_money(result + _total)} യിൽ നിന്ന് ${_money(_total)} ചെലവ് കുറച്ചു.'),
      ],
      if (_extras == 0)
        brief.caution
      else
        _t('Deduct any costs still missing.',
            'വിട്ടുപോയ ചെലവുകൾ കൂടി കുറയ്ക്കണം.'),
      if (detailed || s?.temperatureRisk == true) brief.why,
    ].join(' ');
  }

  String _budgetAnswer() {
    final gap = _budget! - _total;
    final amount = _money(gap.abs());
    return gap < 0
        ? _t(
            'You’re about $amount short of the estimated ${_money(_total)}. Shall we compare another crop?',
            'കണക്കാക്കിയ ${_money(_total)} തികയ്ക്കാൻ $amount കൂടി വേണം. വേറെ വിള നോക്കണോ?')
        : _t(
            'Your budget covers ${_money(_total)}, with $amount to spare before any other bills.',
            'ചെലവിന് ${_money(_total)} മാറ്റിവെച്ചാൽ ബജറ്റിൽ $amount ബാക്കിയുണ്ട്. മറ്റ് ചെലവുകളും ഓർക്കണം.');
  }

  String clarify({bool offline = false}) {
    final prefix =
        offline ? _t('I couldn’t reach the adviser. ', 'സേവനം ലഭ്യമല്ല. ') : '';
    if (_waiting == _Input.budget) {
      return prefix +
          _t('How much can you spend on ${brief.name}? Say the total in rupees.',
              '${brief.name} കൃഷിക്ക് ആകെ എത്ര രൂപ മാറ്റിവയ്ക്കാം?');
    }
    if (_waiting == _Input.extras) {
      return prefix +
          _t('What extra amount should I include? Say the total in rupees.',
              'അധികമായി എത്ര രൂപ കൂടി ചേർക്കണം?');
    }
    _clarifying = true;
    return prefix +
        _t('For ${brief.name}, do you mean the money to start, the selling price, or what you’ll take home?',
            '${brief.name} കൃഷി തുടങ്ങാനുള്ള പണമാണോ, വിൽക്കുന്ന വിലയാണോ, ഒടുവിൽ കിട്ടുന്ന തുകയാണോ ചോദിച്ചത്?');
  }

  String? respondTo(FarmIntent intent) {
    final s = brief.scenario;
    if (s == null) return null;
    switch (intent) {
      case FarmIntent.cash:
        _waiting = _Input.budget;
        return _t(
            'Let’s check before you spend. How much can you set aside for this crop without borrowing?',
            'ആദ്യം കണക്ക് നോക്കാം. കടം വാങ്ങാതെ ഈ കൃഷിക്ക് എത്ര രൂപ മാറ്റിവയ്ക്കാം?');
      case FarmIntent.transport:
        _waiting = _Input.extras;
        return _t(
            'That trip can eat into your earnings. How much should we allow for all the extra costs, including the driver?',
            'വണ്ടിക്കൂലി കൂടി നോക്കാം. ഡ്രൈവറുടെ കൂലിയടക്കം അധിക ചെലവ് ആകെ എത്ര രൂപ വരും?');
      case FarmIntent.downside:
        return _t('Let’s check a lower price, just in case. ',
                'വില താഴുന്ന സാഹചര്യം കൂടി നോക്കാം. ') +
            answer('price drops 20%')!;
      case FarmIntent.livelihood:
        return _balance(_price ?? s.quote.price);
      case FarmIntent.recovery:
        return answer('break even');
      case FarmIntent.switchCrop:
        return brief.reply('compare');
      case FarmIntent.uncertainty:
        _clarifying = true;
        return _t(
            'We can take this slowly. Is it finding the money to start, or getting a fair price at harvest?',
            'നമുക്ക് ഓരോന്നായി നോക്കാം. കൃഷി തുടങ്ങാനുള്ള പണമാണോ, വിളവെടുക്കുമ്പോഴുള്ള വിലയാണോ കൂടുതൽ വിഷമം?');
      case FarmIntent.other:
        return null;
    }
  }

  String? answer(String question) {
    final raw = question.toLowerCase().trim();
    final casual = raw.replaceFirst(RegExp(r'[.!?]+$'), '');
    if (const {
      'hey',
      'hi',
      'hello',
      'hey there',
      'ഹായ്',
      'നമസ്കാരം',
      'ഹലോ',
      'hai'
    }.contains(casual)) {
      return _t(
          'Hi! We can check what ${brief.name} could leave you after costs.',
          'നമസ്കാരം! ${brief.name} കൃഷിയിൽ ചെലവ് കഴിഞ്ഞ് എത്ര കിട്ടുമെന്ന് നോക്കാം.');
    }
    if (const {'thanks', 'thank you', 'thanks a lot', 'നന്ദി', 'ശരി നന്ദി'}
        .contains(casual)) {
      return _t(
          'You’re welcome. If the selling price changes, we can check the figures again.',
          'സന്തോഷം. വില മാറിയാൽ നമുക്ക് വീണ്ടും കണക്ക് നോക്കാം.');
    }
    if (const {
      'what do you mean',
      'i didn’t understand',
      "i didn't understand",
      'മനസ്സിലായില്ല',
      'മനസിലായില്ല',
      'എങ്ങനെ'
    }.contains(casual)) {
      final sales = brief.scenario == null
          ? brief.cost + brief.earnings
          : ((_price ?? brief.scenario!.quote.price) * brief.scenario!.saleKg)
              .round();
      return _t(
          'Start with ${_money(sales)} in estimated sales. Subtract ${_money(_total)} in costs. That leaves ${_money(sales - _total)}. ${brief.caution}',
          'വിൽപ്പനയിൽ ഏകദേശം ${_money(sales)} കിട്ടാം. അതിൽ നിന്ന് ${_money(_total)} ചെലവ് കുറച്ചാൽ ${_money(sales - _total)}. ${brief.caution}');
    }
    final s = brief.scenario;
    if (s == null) return brief.reply(question);
    final q = raw.replaceAll(RegExp(r'(?<=[0-9]),(?=[0-9])'), '');
    bool has(List<String> words) => words.any(q.contains);
    final yes = const {
      'yes',
      'yes please',
      'ok',
      'okay',
      'ശരി',
      'അതെ',
      'വേണം',
      'നോക്കാം',
      'ആ',
      'നോക്കൂ'
    }.contains(q);
    final clarifying = _clarifying;
    _clarifying = false;
    if (clarifying && !RegExp(r'[0-9]').hasMatch(q)) {
      if (has([
        'take home',
        'left over',
        'third',
        'profit',
        'last one',
        'കിട്ടുന്ന',
        'ഒടുവിൽ',
        'ലാഭ',
        'മൂന്നാമ'
      ])) {
        return respondTo(FarmIntent.livelihood);
      }
      if (has(['selling price', 'വിൽക്കുന്ന വില'])) return brief.reply('price');
      if (has(
          ['price', 'market', 'selling', 'second', 'വില', 'രണ്ടാമ', 'vila'])) {
        return respondTo(FarmIntent.downside);
      }
      if (has([
        'start',
        'money',
        'first',
        'cash',
        'പണം',
        'കാശ്',
        'ആദ്യ',
        'paisa'
      ])) {
        return respondTo(FarmIntent.cash);
      }
    }
    final compareNext = _compareNext;
    _compareNext = false;
    if (yes && compareNext) return brief.reply('compare');
    final opening = _opening;
    _opening = false;
    if (has(['reset', 'start over', 'ആദ്യം മുതൽ'])) {
      _extras = 0;
      _price = null;
      _budget = null;
      _waiting = null;
      _opening = true;
      return brief.intro;
    }
    if (const {'no', 'വേണ്ട', 'ഇല്ല', 'cancel'}.contains(q)) {
      _waiting = null;
      return _t('Okay. We’ll keep the current figures.',
          'ശരി. ഇപ്പോഴത്തെ കണക്ക് തന്നെ വയ്ക്കാം.');
    }
    final numbers = RegExp(r'[0-9]+(?:[.][0-9]+)?').allMatches(q).toList();
    final n = numbers.length == 1 ? double.tryParse(numbers.first[0]!) : null;
    final bare = RegExp(
            r'^(?:₹|rs[.]?|രൂപ)? *[0-9]+(?:[.][0-9]+)? *(?:rupees?|രൂപ)?[.?!]?$')
        .hasMatch(q);
    if (numbers.isEmpty &&
        !yes &&
        !brief.prompts.any((p) => p.toLowerCase() == q) &&
        !const {
          'extra costs',
          'my budget',
          'break even',
          'അധിക ചെലവ്',
          'ബജറ്റ്',
          'മുതൽ കിട്ടാൻ',
          'compare',
          'another crop'
        }.contains(q)) {
      final intent = FarmIntentModel.instance.classify(q);
      if (intent != FarmIntent.other) return respondTo(intent);
    }
    final budget = has([
          'budget',
          'i have ₹',
          'can afford',
          'ബജറ്റ്',
          'കയ്യിൽ',
          'കൈയിൽ'
        ]) ||
        RegExp(r'i have (?:only )?[0-9,.]+ *(?:rupees|rs|in cash)').hasMatch(q);
    if (_budget != null &&
        budget &&
        numbers.isEmpty &&
        has(['enough', 'afford', 'left', 'തികയു', 'മതിയോ', 'ബാക്കി'])) {
      _compareNext = _budget! < _total;
      return _budgetAnswer();
    }
    final extras = has([
      'extra cost',
      'additional cost',
      'extra expense',
      'അധിക ചെല',
      'അധികം',
      'അധിക യാത്ര',
      'transport',
      'യാത്രച്ചെല',
      'വണ്ടിക്കൂലി'
    ]);
    final input = budget
        ? _Input.budget
        : extras || yes && opening
            ? _Input.extras
            : bare
                ? _waiting
                : null;
    if (input != null &&
        (has(['per kg', '/kg', 'per kilo', 'a kilo', 'കിലോയ്ക്ക്']) ||
            has(['%', 'percent', 'ശതമാനം']))) {
      _waiting = input;
      return _t('Let’s take one figure at a time. What’s the total in rupees?',
          'ഓരോന്നായി നോക്കാം. ആകെ എത്ര രൂപയാണ്?');
    }
    if (input != null) {
      _waiting = input;
      if (n == null ||
          !n.isFinite ||
          n > 1000000000 ||
          has([
            '%',
            '-',
            'lakh',
            'ലക്ഷ',
            'thousand',
            'ആയിര',
            'per kg',
            '/kg',
            'per trip',
            'per acre',
            'കിലോ',
            'ഏക്കർ',
            ' km',
            'acres',
            'hectare',
            'per day',
            'litre',
            'liter',
            'kilomet',
            'കി.മീ',
            'ദിവസം',
            'ലിറ്റർ'
          ])) {
        return input == _Input.budget
            ? _t('How many rupees can you set aside for this crop?',
                'ഈ കൃഷിക്ക് എത്ര രൂപ മാറ്റിവയ്ക്കാം?')
            : _t(
                'How much extra for the whole harvest? Give one total in rupees, including transport, labour and interest only if missing.',
                'ഇനിയും ചേർക്കാനുള്ള യാത്രച്ചെലവ്, പണിക്കൂലി, പലിശ എന്നിവ കൂടി ആകെ എത്ര രൂപ വരും?');
      }
      _waiting = null;
      if (input == _Input.budget) {
        _budget = n;
        _compareNext = n < _total;
        return _budgetAnswer();
      }
      _extras = n;
      return _t('I’ve set extra costs to ${_money(n)}. ',
              'അധിക ചെലവ് ${_money(n)} ആയി കണക്കാക്കി. ') +
          _balance(_price ?? s.quote.price);
    }
    _waiting = null;
    if (has(['compare', 'another crop', 'വേറെ വിള', 'മറ്റു വിള', 'താരതമ്യം'])) {
      return brief.reply('compare');
    }
    if (has([
      'break even',
      'break-even',
      'minimum price',
      'മിനിമം',
      'മുതൽ കിട്ട',
      'ചെലവ് കിട്ട'
    ])) {
      final threshold = (_total / s.saleKg * 100).ceil() / 100;
      return _t(
          'You need at least ₹${threshold.toStringAsFixed(2)} a kilo to cover ${_money(_total)}.',
          '${_money(_total)} തിരിച്ചു കിട്ടാൻ കിലോയ്ക്ക് ₹${threshold.toStringAsFixed(2)} എങ്കിലും വേണം.');
    }
    final drop = has(['drop', 'falls', 'fall by', 'കുറഞ്ഞ', 'ഇടിഞ്ഞ']);
    if (drop && has(['price', 'വില', '%', 'percent', 'ശതമാനം'])) {
      if (numbers.isNotEmpty &&
          (n == null || n > 100 || !has(['%', 'percent', 'ശതമാനം']))) {
        return _t('What percentage price drop should we try?',
            'വില എത്ര ശതമാനം കുറച്ച് നോക്കണം?');
      }
      _price = s.quote.price * (1 - (n ?? 20) / 100);
      return _t('If the market price falls ${n ?? 20}%, ',
              'വിപണി വില ${n ?? 20}% കുറഞ്ഞാൽ ') +
          _balance(_price!);
    }
    if (n != null &&
        n.isFinite &&
        n <= 100000 &&
        !drop &&
        has([
          'per kg',
          '/kg',
          'a kilo',
          'per kilo',
          'കിലോയ്ക്ക്',
          'കിലോക്ക്'
        ]) &&
        !has(['%', '-', 'cost', 'ചെലവ്'])) {
      _price = n;
      return _balance(n);
    }
    if (_extras != 0 || _price != null) {
      if (has(
          ['profit', 'earn', 'left', 'balance', 'ലാഭ', 'മിച്ചം', 'ബാക്കി'])) {
        return _balance(_price ?? s.quote.price);
      }
      if (has(['total cost', 'ആകെ ചെലവ്']) || q == 'cost' || q == 'ചെലവ്') {
        return _t(
            'That’s ${_money(brief.cost)} for cultivation plus ${_money(_extras)} extra, or ${_money(_total)} in all.',
            'കൃഷിക്ക് ${_money(brief.cost)}, അധികം ${_money(_extras)}. ആകെ ${_money(_total)}.');
      }
    }
    return brief.reply(question);
  }
}
