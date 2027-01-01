import 'indic_digits.dart';
import 'extra_income.dart';
import 'plot_budget.dart';
import 'spoken_amount.dart';
import 'farm_questions.dart';
import '../services/farm_reference.dart';
import 'crop_guide.dart';
import 'farm_income.dart';
import 'plot_outlook.dart';
import '../services/market_service.dart';

/// A snapshot is read again for every turn. It is never a model prompt.
typedef PlotVoiceData = ({
  String? planted,
  String? suggested,
  String summary,
  String? rain,
  String? price,
  String? reason,
});

enum _Topic { rain, price, action, reason, today, detail, compare }

class PlotDialogue {
  final PlotVoiceData Function() read;
  final bool ml;
  PlotDialogue(this.read, this.ml,
      {this.quote,
      this.savedQuote,
      this.dayRain,
      this.support,
      this.options,
      this.household,
      this.extraIdeas,
      this.openingExtra,
      this.offer,
      this.costs,
      this.survey,
      this.canCheckOffer});
  final SurveyMargin? Function(String cropId)? survey;
  String? _surveyCrop;
  final String? Function(double price)? offer;
  final String? Function()? costs;
  final bool Function()? canCheckOffer;
  String? _offerCrop;
  bool get awaitingOffer => _offerCrop != null;
  String askOffer(String crop, {String? surveyId}) {
    _surveyCrop = surveyId;
    _offerCrop = crop;
    return t('What does the buyer offer per kilo of $crop?',
        '$crop കിലോയ്ക്ക് എത്ര കിട്ടും?');
  }

  // Speech services sometimes transcribe small rupee amounts as words.
  // Only accept an entire price, never a number extracted from a sentence.
  static double? spokenPrice(String text) {
    final raw = _amount.firstMatch(SpokenAmount.normalize(text))?[1];
    return raw == null ? null : double.tryParse(raw);
  }

  static bool mayContainPrice(String text) => RegExp(
          r'[₹0-9൦-൯]|രൂപ|കിലോ|rupee|\b(?:kg|kilo|rupa|roopa|kilokku|kiloykku)\b',
          caseSensitive: false)
      .hasMatch(normalizeIndicDigits(text));

  static final _amount = RegExp(
      r'^(?:₹\s*|rs\.?\s*)?(\d{1,6}(?:\.\d{1,2})?)(?:\s*(?:rupees?|rs|രൂപ|രൂപയ്ക്ക്|rupa|roopa))?$');
  static final _perKg = RegExp(
      r'^(?:(?:the )?buyer (?:offers?|says|will pay) |what if i get )?(.+?)\s*(?:/|per |a |ഒരു )(?:kg|kilo|kilogram|കിലോ)$');
  static final _kiloFirst = RegExp(
      r'^(?:ഒരു )?(?:കിലോയ്ക്ക്|കിലോക്ക്|kilokku|kiloykku|per kg|per kilo) (.+)$');
  final Map<FarmUnit, String> Function()? household;
  final List<ExtraIdea> Function()? extraIdeas;
  final ExtraKind? openingExtra;
  late final _extra = PlotBudget(ml);
  ExtraKind? _focus;
  String? get extraPrompt => _extra.active ? _extra.prompt : null;

  String? opening() {
    if (openingExtra == null) return answer('my farm');
    final idea =
        extraIdeas?.call().where((i) => i.kind == openingExtra).firstOrNull;
    if (idea == null || read().planted == null) {
      return t('Check the selected plot again.', 'കൃഷിയിടം വീണ്ടും നോക്കൂ.');
    }
    _focus = idea.kind;
    return _extra.start(extra: idea);
  }

  String? _extraReply(String q, String words, PlotVoiceData data) {
    final choices = data.planted == null
        ? const <ExtraIdea>[]
        : extraIdeas?.call() ?? const <ExtraIdea>[];
    if (_extra.active) {
      if (!choices
          .any((idea) => idea.kind == _extra.extraKind && !idea.blocked)) {
        _extra.clear();
        _focus = null;
        return t('The field details changed. Start again.',
            'വിവരം മാറി. വീണ്ടും തുടങ്ങൂ.');
      }
      return _extra.reply(words);
    }
    if (choices.isEmpty) return null;
    final kind = switch (q) {
      'banana leaf' ||
      'banana leaves' ||
      'sell banana leaves' ||
      'can i sell banana leaves' ||
      'leaf sales' ||
      'വാഴയില' ||
      'വാഴയില വിൽക്കാമോ' ||
      'വാഴയില വിറ്റാൽ ലാഭം ഉണ്ടാകുമോ' ||
      'can i sell banana leaf' ||
      'വാഴ ഇല' ||
      'vazhayila' =>
        ExtraKind.leaves,
      'banana stem' ||
      'banana stems' ||
      'banana fibre' ||
      'വാഴപ്പിണ്ടി' ||
      'വാഴത്തടി' ||
      'വാഴനാര്' =>
        ExtraKind.stems,
      'straw' || 'paddy straw' || 'വൈക്കോൽ' || 'vaikkol' => ExtraKind.straw,
      'fish' ||
      'what about fish' ||
      'fish farming' ||
      'മീൻ' ||
      'മീൻ കൃഷി' ||
      'meen' ||
      'meen krishi'
          when choices.any((i) => i.kind == ExtraKind.riceFish) &&
              household?.call().containsKey(FarmUnit.fish) != true =>
        ExtraKind.riceFish,
      'rice fish' ||
      'rice and fish' ||
      'fish in paddy' ||
      'fish cultivation in paddy field' ||
      'fish farming in paddy field' ||
      'fish in paddy field' ||
      'fish in my paddy field' ||
      'നെല്ലും മീനും' ||
      'പാടത്ത് മീൻ' ||
      'പാടത്ത് മീൻ കൃഷി' ||
      'നെൽപ്പാടത്തിൽ മീൻ വളർത്താമോ' ||
      'നെൽപ്പാടത്തിൽ മീൻ' ||
      'പാടത്ത് മീൻ വളർത്താമോ' ||
      'padathil meen' =>
        ExtraKind.riceFish,
      _ => null
    };
    final requested = const {
      'other income',
      'extra income',
      'more income',
      'how can i earn more',
      'വേറെ വരുമാനം',
      'കൂടുതൽ വരുമാനം',
      'വേറെ എന്ത് ചെയ്യാം',
      'vere enthu cheyyam'
    }.contains(q);
    final check = const {
      'check extra income',
      'check this idea',
      'കൂടുതൽ വരുമാനം നോക്കാം',
      'കണക്ക് നോക്കാം',
      'kanakku nokkam'
    }.contains(q);
    final next = const {'another idea', 'next idea', 'വേറെ വഴി', 'അടുത്ത വഴി'}
        .contains(q);
    final why = _focus != null &&
        const {'why', 'എന്തുകൊണ്ട്', 'enthukondu'}.contains(q);
    if (!requested && kind == null && !check && !next && !why) {
      _focus = null;
      return null;
    }
    final id =
        kind ?? (requested ? choices.first.kind : _focus ?? choices.first.kind);
    final index = choices.indexWhere((idea) => idea.kind == id);
    if (index < 0) {
      return t('That idea belongs to a different crop.',
          'ആ വഴി മറ്റൊരു വിളയ്ക്കാണ്.');
    }
    final idea = choices[next ? (index + 1) % choices.length : index];
    _focus = idea.kind;
    if (why) {
      return [
        if (idea == choices.first) extraOrderReason(choices, ml),
        idea.explanation(ml)
      ].whereType<String>().join(' ');
    }
    if (check) return _extra.start(extra: idea);
    return [
      '${idea.name}. ${idea.action}',
      if (!idea.blocked)
        t('Say “check extra income” to try a price.',
            'വില നോക്കാൻ “കണക്ക് നോക്കാം” എന്ന് പറയൂ.'),
      if (choices.length > 1)
        t('Or say “next idea”.', 'അല്ലെങ്കിൽ “വേറെ വഴി” എന്ന് പറയൂ.')
    ].join(' ');
  }

  final ({String? alternative, String? profit}) Function()? options;
  bool _startComparison = false;
  bool takeComparisonRequest() {
    final result = _startComparison;
    _startComparison = false;
    return result;
  }

  final Future<String?> Function(String)? quote;
  final Future<String?> Function(String)? savedQuote;
  final String? Function(int dayOffset)? dayRain;
  bool _discussingRain = false;

  static const _rainDays = {
    'rain today': 0,
    'will it rain today': 0,
    'ഇന്ന് മഴ ഉണ്ടോ': 0,
    'ഇന്ന് മഴ പെയ്യുമോ': 0,
    'ഇന്ന് മഴയുണ്ടോ': 0,
    'innu mazha undo': 0,
    'आज बारिश होगी': 0,
    'rain tomorrow': 1,
    'tomorrow rain': 1,
    'will it rain tomorrow': 1,
    'നാളെ മഴയുണ്ടോ': 1,
    'നാളെ മഴ ഉണ്ടോ': 1,
    'നാളെ മഴ പെയ്യുമോ': 1,
    'naale mazha undo': 1,
    'nale mazha undo': 1,
    'naale mazha peyyumo': 1,
    'कल बारिश होगी': 1,
    'நாளை மழை வருமா': 1,
    'రేపు వర్షం వస్తుందా': 1,
    'will it rain the day after tomorrow': 2,
    'മറ്റന്നാൾ മഴ പെയ്യുമോ': 2,
  };
  static const _rainFollowUp = {
    'today': 0,
    'what about today': 0,
    'ഇന്നോ': 0,
    'ഇന്ന്': 0,
    'innu': 0,
    'tomorrow': 1,
    'what about tomorrow': 1,
    'and tomorrow': 1,
    'നാളെയോ': 1,
    'നാളെ': 1,
    'naale': 1,
    'nale': 1,
    'നാളത്തെ കാര്യമോ': 1,
    'day after tomorrow': 2,
    'the day after tomorrow': 2,
    'മറ്റന്നാൾ': 2,
    'മറ്റന്നാളോ': 2,
  };
  final SupportPrice? Function(String crop)? support;
  String? _requestedCrop;
  int _lookup = 0;
  Future<String> resolve(String fallback, {bool offline = false}) async {
    final lookup = _lookup;
    final name = _requestedCrop;
    _requestedCrop = null;
    if (name == null || (quote == null && !offline && savedQuote == null)) {
      return fallback;
    }
    final fetch = offline ? savedQuote : quote ?? savedQuote;
    if (fetch != null) {
      try {
        final value = await fetch(name).timeout(const Duration(seconds: 5));
        final current = read();
        if (lookup == _lookup &&
            (current.planted ?? current.suggested) == name &&
            value != null &&
            value.trim().isNotEmpty) {
          return value;
        }
      } catch (_) {
        // Keep unavailable quotes distinct from model forecasts.
      }
    }
    if (offline) {
      fallback = t('I can’t check today’s market offline.',
          'ഓഫ്‌ലൈനിൽ ഇന്നത്തെ വില അറിയാനാകില്ല.');
    }
    final current = read();
    if (lookup != _lookup || (current.planted ?? current.suggested) != name) {
      return fallback;
    }
    final policy = support?.call(name);
    if (policy != null) fallback = '$fallback ${policy.speak(ml)}';
    if (current.planted != null) {
      _pending = _Topic.compare;
      return '$fallback ${t("Shall I compare two buyer offers after selling costs?", "വിൽപ്പനച്ചെലവ് കഴിഞ്ഞ് രണ്ട് വിലകളും താരതമ്യം ചെയ്യട്ടേ?")}';
    }
    if (canCheckOffer?.call() == true) return '$fallback ${askOffer(name)}';
    return '$fallback ${t("Ask two buyers what they will pay after pickup.", "വണ്ടിക്കൂലി കഴിഞ്ഞ് എത്ര കിട്ടുമെന്ന് രണ്ടു വാങ്ങുന്നവരോട് ചോദിക്കൂ.")}';
  }

  _Topic? _pending;
  bool get awaitingAnswer => _pending != null;
  String? _subject;
  String? _rest;
  String t(String en, String mal) => ml ? mal : en;
  void clear() {
    _extra.clear();
    _focus = null;
    _discussingRain = false;
    _lookup++;
    _surveyCrop = null;
    _offerCrop = null;
    _startComparison = false;
    _requestedCrop = null;
    _pending = null;
    _subject = null;
    _rest = null;
  }

  static const _yes = {
    'yes',
    'yes please',
    'അതേ',
    'പറഞ്ഞോളൂ',
    'ആ പറയൂ',
    'ശരി പറയൂ',
    'paranjolu',
    'haan',
    'हाँ',
    'ஆமாம்',
    'అవును',
    'ಹೌದು',
    'sure',
    'ok',
    'okay',
    'tell me',
    'go on',
    'അതെ',
    'വേണം',
    'ശരി',
    'പറയൂ',
    'പറയു',
    'ഉം',
    'athe',
    'venam',
    'parayu',
    'venum',
    'aam',
    'aanu',
    'വേണം പറയൂ',
    'അതെ പറയൂ',
    'yes go ahead',
    'please do',
    'yes tell me'
  };
  static const _no = {
    'no',
    'no thanks',
    'വേണ്ട',
    'ഇല്ല',
    'venda',
    'വേണ്ടാ',
    'ഇപ്പം വേണ്ട',
    'नहीं',
    'வேண்டாம்',
    'వద్దు',
    'ಬೇಡ'
  };
  bool shortFollowUp(String words) {
    final q = CropGuide.clean(words);
    // Only recover complete read-only intents from partial recognition.
    return const {
          'rain',
          'today',
          'ഇന്നത്തെ പണി',
          'ഇന്നത്തെ വില',
          'price today',
          'weather',
          'profit',
          'price',
          'why',
          'മഴ',
          'കാലാവസ്ഥ',
          'ലാഭം',
          'വില',
          'എന്തുകൊണ്ട്',
          'വില എത്ര',
          'labham',
          'mazha',
          'other crops',
          'മറ്റു വിളകൾ',
          'വേറെ വിള',
          'vere vila'
        }.contains(q) ||
        (_pending != null && (_yes.contains(q) || _no.contains(q)));
  }

  static bool _namedPrice(String query, String selected) {
    final name = switch (SupportPrice.key(selected)) {
      'paddy' => r'(?:paddy|നെല്ല്|നെല്ലിന്റെ|നെല്ലിന്|nellu|nellinte)',
      'groundnut' =>
        r'(?:groundnut|നിലക്കടല|നിലക്കടലയുടെ|നിലക്കടലയ്ക്ക്|nilakkadala)',
      _ => null,
    };
    return name != null &&
        RegExp("^(?:ഇന്നത്തെ |ഇന്ന് |innathe |innu |today['’]s )?$name"
                r' (?:ഇന്ന് |ഇന്നത്തെ )?(?:വില(?: എത്ര| എത്രയാണ്)?|vila(?: ethra)?|price(?: today)?)$')
            .hasMatch(query);
  }

  String? answer(String words) {
    _lookup++;
    _requestedCrop = null;
    _startComparison = false;
    final q = FarmQuestions.intent(words) ??
        CropGuide.clean(words).replaceAll(RegExp(r'[,，\s]+'), ' ').trim();
    final extra = _extraReply(q, words, read());
    if (extra != null) {
      _offerCrop = null;
      _surveyCrop = null;
      _pending = null;
      _discussingRain = false;
      return extra;
    }
    final waiting = _offerCrop;
    final requestedId = _surveyCrop;
    _surveyCrop = null;
    _offerCrop = null;
    final pending = _pending;
    _pending = null;
    final day = _rainDays[q] ?? (_discussingRain ? _rainFollowUp[q] : null);
    _discussingRain = day != null;
    if (day != null) {
      return dayRain?.call(day) ??
          t('I don’t have a recent forecast for that day.',
              'ആ ദിവസത്തെ പുതിയ മഴ പ്രവചനം കിട്ടിയിട്ടില്ല.');
    }
    final yes = _yes.contains(q);
    if ((pending != null || waiting != null) && _no.contains(q)) {
      return t('Okay. What else would you like to ask?',
          'ശരി. വേറെ എന്താണ് അറിയേണ്ടത്?');
    }
    final data = read();
    final crop = data.planted ?? data.suggested;
    if (data.planted == null &&
        const {
          'cost',
          'costs',
          'what is the cost',
          'how much will it cost',
          'ചെലവ്',
          'ചിലവ്',
          'ചെലവ് എത്ര',
          'എത്ര ചെലവാകും',
          'എത്ര ചെലവ് വരും',
          'ചെലവ് എത്രയാണ്',
          'chelavu',
          'chelavu ethra',
          'ethra chilavakum'
        }.contains(q)) {
      if (requestedId != null) {
        final selected = survey?.call(requestedId);
        if (selected == null) {
          return t('Check the selected crop again.', 'വിള വീണ്ടും നോക്കൂ.');
        }
        _surveyCrop = requestedId;
        return '${cropLabel(requestedId, ml)}. ${selected.costSummary(ml)}';
      }
      final amount = costs?.call();
      if (amount != null) return amount;
    }
    if (data.planted == null && survey != null) {
      final match = RegExp(
              r'^(?:(?:what about|how about|profit from|profit for) )?(paddy|banana|tapioca|നെല്ല്|നെല്ലിന്|വാഴ|വാഴയ്ക്ക്|കപ്പ|നെല്ലിന്റെ|വാഴയുടെ|കപ്പയുടെ|nellu|vazha|kappa)(?: profit| ലാഭം| ലാഭം എത്ര| labham)?$')
          .firstMatch(q);
      if (match != null) {
        final id = switch (match[1]) {
          'paddy' ||
          'നെല്ല്' ||
          'നെല്ലിന്' ||
          'നെല്ലിന്റെ' ||
          'nellu' =>
            'paddy',
          'banana' || 'വാഴ' || 'വാഴയ്ക്ക്' || 'വാഴയുടെ' || 'vazha' => 'banana',
          _ => 'tapioca',
        };
        final basis = survey!(id);
        if (basis != null) {
          final name = cropLabel(id, ml);
          final target = basis.buyerTarget(ml);
          return [
            '$name.',
            basis.comparison(ml),
            if (target != null) target,
            if (target != null) askOffer(name, surveyId: id),
          ].join(' ');
        }
      }
    }
    if (waiting != null &&
        const {
          "i don't know",
          "don't know",
          "no offer",
          "not sure",
          "അറിയില്ല",
          "വില അറിയില്ല",
          "ariyilla"
        }.contains(q)) {
      return t(
          'Ask two buyers what they pay per kilo after pickup. You can also say “other crops”.',
          'വണ്ടിക്കൂലി കഴിഞ്ഞ് കിലോയ്ക്ക് എത്ര കിട്ടുമെന്ന് രണ്ടു പേരോട് ചോദിക്കൂ. വേണമെങ്കിൽ “മറ്റു വിളകൾ” എന്ന് പറയൂ.');
    }
    if ((offer != null || requestedId != null) && data.planted == null) {
      final input = normalizeIndicDigits(CropGuide.clean(words))
          .replaceAll(RegExp(r'\s+'), ' ');
      final explicit =
          _perKg.firstMatch(input)?[1] ?? _kiloFirst.firstMatch(input)?[1];
      final price = spokenPrice((explicit ?? input).trim());
      if ((explicit != null || waiting != null) &&
          (price != null ||
              RegExp(r'\d|₹|രൂപ|rupee|rupa|roopa').hasMatch(input) ||
              yes)) {
        // Re-read named alternatives on every turn. An expired alternative
        // must never transfer a buyer's quote to the leading crop.
        final selected = requestedId == null ? null : survey?.call(requestedId);
        final subject = requestedId == null ? crop : cropLabel(requestedId, ml);
        if (subject == null ||
            (waiting != null && waiting != subject) ||
            (requestedId != null && selected == null)) {
          return t('Check the selected crop before giving the price.',
              'വില പറയുന്നതിന് മുമ്പ് വിള നോക്കൂ.');
        }
        if (price == null || price <= 0 || price > 100000) {
          return askOffer(subject, surveyId: requestedId);
        }
        if (selected != null) {
          final reply = selected.offer(price, ml);
          // Keep an immediately following per-kilo counteroffer on this crop.
          // A bare number still needs a fresh prompt.
          if (reply != null) _surveyCrop = requestedId;
          return reply == null
              ? t('Check the selected crop again.', 'വിള വീണ്ടും നോക്കൂ.')
              : '$subject. $reply';
        }
        final result = offer!(price);
        if (result != null) return result;
        return t(
            'I need a yield and cost estimate for $crop. Say “check profit” to use your own figures.',
            '$crop വിളവും ചെലവും വേണം. സ്വന്തം കണക്കിന് “ലാഭം നോക്കാം” എന്ന് പറയൂ.');
      }
    }
    _Topic? topic;
    final named = crop?.trim().toLowerCase();
    final steps = data.planted == null ? null : household?.call();
    final unit = switch (q) {
      'eggs' ||
      'poultry' ||
      'chickens' ||
      'what about poultry' ||
      'കോഴി' ||
      'മുട്ട' ||
      'kozhi' ||
      'mutta' =>
        FarmUnit.birds,
      'animals' ||
      'dairy' ||
      'milk' ||
      'cattle' ||
      'പാൽ' ||
      'പശു' ||
      'പശുക്കൾ' ||
      'pashu' ||
      'paal' =>
        FarmUnit.animals,
      'fish' ||
      'pond' ||
      'fish farming' ||
      'what about fish' ||
      'മീൻ' ||
      'മീൻ കൃഷി' ||
      'meen' ||
      'meen krishi' =>
        FarmUnit.fish,
      _ => null,
    };
    if (unit != null && steps?[unit] != null) return steps![unit];
    if (steps != null &&
        steps.isNotEmpty &&
        const {
          'other income',
          'more income',
          'what else can i do',
          'വേറെ വരുമാനം',
          'വേറെ എന്ത് ചെയ്യാം',
          'vere enthu cheyyam'
        }.contains(q)) {
      return steps.values.join(' ');
    }
    if ((yes ||
            (pending == _Topic.detail &&
                const {'more', 'tell me more', 'കൂടുതൽ', 'കൂടുതൽ പറയൂ'}
                    .contains(q))) &&
        pending != null) {
      if (crop != _subject) {
        return t('The crop information changed. Shall we check the plot again?',
            'വിളയുടെ വിവരം മാറി. സ്ഥലം വീണ്ടും പരിശോധിക്കട്ടേ?');
      }
      topic = pending;
    } else if (data.planted == null &&
        const {
          'other crops',
          'another crop',
          'any other crop',
          'what else can i grow',
          'side crop',
          'alternative',
          'what else',
          'വേറെ വിള',
          'മറ്റു വിളകൾ',
          'വേറെ എന്ത് നടാം',
          'വേറെ എന്ത് കൃഷി ചെയ്യാം',
          'ഉപവിള',
          'vere vila',
          'vere enthu nadam',
          'vere entha nadam'
        }.contains(q)) {
      return options?.call().alternative ??
          t('I can’t confirm another crop for this plot. Check water and soil before splitting the field.',
              'ഈ സ്ഥലത്തിന് മറ്റൊരു വിള ഉറപ്പിക്കാനായില്ല. സ്ഥലം വിഭജിക്കും മുമ്പ് മണ്ണും വെള്ളവും പരിശോധിക്കൂ.');
    } else if (const {
      'profit',
      'my profit',
      'how much profit',
      'will i make a profit',
      'how much can i earn',
      'ലാഭം',
      'എത്ര ലാഭം കിട്ടും',
      'ലാഭം ഉണ്ടാകുമോ',
      'ലാഭം എത്ര',
      'എനിക്ക് എത്ര ലാഭം കിട്ടും',
      'എന്റെ ലാഭം എത്രയാണ്',
      'ലാഭം എത്രയാണ്',
      'എത്ര ലാഭം കിട്ടും എനിക്ക്',
      'enik ethra labham kittum',
      'enikku ethra labham kittum',
      'labham ethraya',
      'labham',
      'labham ethra',
      'ethra labham kittum',
      'laabham',
      'labham undakumo'
    }.contains(q)) {
      _subject = crop;
      if (data.planted != null) {
        _pending = _Topic.compare;
        return t(
            'Profit depends on costs and the price you get. Shall I compare two buyer offers after deductions?',
            'ചെലവും കിട്ടുന്ന വിലയും അനുസരിച്ചാണ് ലാഭം. കിഴിവുകൾ കഴിഞ്ഞ് ഏത് വാങ്ങുന്നയാൾ കൂടുതൽ തരുമെന്ന് നോക്കട്ടേ?');
      }
      final advice = options?.call().profit;
      if (crop != null && canCheckOffer?.call() == true) {
        return [if (advice != null) advice, askOffer(crop)].join(' ');
      }
      if (advice != null) return advice;
      if (data.summary.trim().isNotEmpty) return data.summary;
      return t('Select your plot so I can compare crop costs and prices.',
          'വിളകളുടെ ചെലവും വിലയും നോക്കാൻ കൃഷിയിടം തിരഞ്ഞെടുക്കൂ.');
    } else if (const {
          'today’s price',
          "today's price",
          'price today',
          'market price today',
          'what is the price today',
          'ഇന്നത്തെ വില',
          'ഇന്ന് വില എത്ര',
          'ഇന്നത്തെ വില എത്ര',
          'innathe vila',
          'innu vila ethra'
        }.contains(q) ||
        (named != null && _namedPrice(q, named)) ||
        (named != null &&
            {
              '$named price today',
              'today’s $named price',
              'ഇന്ന് $named വില എത്ര',
              'ഇന്നത്തെ $named വില'
            }.contains(q))) {
      topic = _Topic.today;
    } else if (RegExp(
                r'^(why|why that|why this crop|എന്തുകൊണ്ട്|എന്തിന്|എന്താ കാരണം|enthukondu)$')
            .hasMatch(q) &&
        _subject != null &&
        data.planted == null) {
      topic = _Topic.reason;
    } else if (RegExp(
            r'^(will it rain|rain|rain forecast|what about (the )?(rain|weather)|weather|മഴ|മഴ പെയ്യുമോ|മഴയുണ്ടോ|മഴ ഉണ്ടോ|കാലാവസ്ഥ|mazha undo|mazha peyyumo)$')
        .hasMatch(q)) {
      topic = _Topic.rain;
    } else if (RegExp(
            r'^(price|market price|what about (the )?price|how much per kg|വില|വില എത്ര|വില എത്രയാണ്|വില കൂടുമോ|വില കുറയുമോ|വിലയോ|vila ethra)$')
        .hasMatch(q)) {
      topic = _Topic.price;
    } else if (const {
          'today',
          'what should i do today',
          'what do i do today',
          'today’s work',
          'എന്താണ് ഇന്ന് ചെയ്യേണ്ടത്',
          'ഇന്ന് എന്ത് ചെയ്യണം',
          'ഇന്ന് എന്തു ചെയ്യണം',
          'ഇന്ന് എന്താ ചെയ്യേണ്ടത്',
          'ഇന്നത്തെ പണി',
          'innu entha cheyyendath',
          'innu enthu cheyyanam',
          'innu entha cheyyanam',
          'inn entha cheyyande'
        }.contains(q) &&
        data.summary.trim().isNotEmpty) {
      return data.summary;
    } else if ((data.planted == null &&
            const {
              'what should i grow',
              'what should i plant',
              'best crop',
              'which crop is best',
              'which crop is best for my field',
              'entha nadendath',
              'ethu vila nadanam',
              'enthu krishi cheyyanam',
              'എന്ത് നടണം',
              'ഏതു വിളയാണ് നല്ലത്',
              'എന്ത് കൃഷി ചെയ്യണം',
              'ഏറ്റവും നല്ല വിള ഏതാണ്'
            }.contains(q)) ||
        RegExp(r'^(what now|what should i do|my farm|എന്ത് ചെയ്യണം|എന്തു ചെയ്യണം|എന്റെ കൃഷി)$')
            .hasMatch(q) ||
        (RegExp(r'my farm|ente krishi|എന്റെ കൃഷി|എൻറെ കൃഷി').hasMatch(q) &&
            RegExp(r'how (is|.s) my farm|my farm doing|കൃഷി എങ്ങ|ലാഭ|engh?ane|enghne|pokunnu|labham|profit')
                .hasMatch(q)) ||
        RegExp(r'^(how (can|do) i (increase|make|improve) (my )?(profit|income|more money)|ലാഭം എങ്ങനെ കൂട്ടാം|എങ്ങനെ ലാഭം ഉണ്ടാക്കാം|labham engane kootam)$')
            .hasMatch(q)) {
      topic = _Topic.action;
    }
    if (topic == null) return null;
    _subject = crop;
    final label = crop == null ? '' : cropLabel(crop, ml);
    switch (topic) {
      case _Topic.compare:
        _startComparison = true;
        return null;
      case _Topic.today:
        if (crop == null) {
          return t('Which crop do you want a price for?',
              'ഏത് വിളയുടെ വിലയാണ് അറിയേണ്ടത്?');
        }
        _requestedCrop = crop;
        return t('I couldn’t verify today’s price for $label here.',
            '$label ഇന്നത്തെ വില ഇവിടെ ഉറപ്പിക്കാനായില്ല.');
      case _Topic.rain:
        _discussingRain = true;
        return data.rain ??
            t('I don’t have a fresh rain forecast for this plot.',
                'ഈ സ്ഥലത്തെ പുതിയ മഴ പ്രവചനം കിട്ടിയിട്ടില്ല.');
      case _Topic.price:
        if (crop == null) {
          return t('Which crop do you want a price for?',
              'ഏത് വിളയുടെ വിലയാണ് അറിയേണ്ടത്?');
        }
        if (data.price != null) return '$label. ${data.price}';
        final policy = support?.call(crop);
        if (policy != null) {
          final info = policy.speak(ml);
          if (data.planted != null) {
            _pending = _Topic.compare;
            return '$info ${t("Shall I compare two buyer offers after selling costs?", "വിൽപ്പനച്ചെലവ് കഴിഞ്ഞ് രണ്ട് വിലകളും താരതമ്യം ചെയ്യട്ടേ?")}';
          }
          return canCheckOffer?.call() == true
              ? '$info ${askOffer(crop)}'
              : info;
        }
        if (data.planted != null) {
          _pending = _Topic.compare;
          return t(
              'I can’t verify a price forecast for $label. Shall I compare two buyer offers after selling costs?',
              '$label വില എത്രയാകുമെന്ന് ഉറപ്പില്ല. വിൽപ്പനച്ചെലവ് കഴിഞ്ഞ് ഏത് വാങ്ങുന്നയാൾ കൂടുതൽ തരുമെന്ന് നോക്കട്ടേ?');
        }
        if (canCheckOffer?.call() == true) return askOffer(crop);
        return t(
            'I can’t verify a price forecast for $label. Check a local buyer’s offer before deciding.',
            '$label വില എത്രയാകുമെന്ന് ഉറപ്പില്ല. തീരുമാനിക്കും മുമ്പ് നാട്ടിലെ വാങ്ങുന്നവരോട് വില ചോദിക്കൂ.');
      case _Topic.detail:
        final remaining = _rest;
        _rest = null;
        return remaining;
      case _Topic.reason:
        final sentences = data.reason?.split(RegExp(r'(?<=[.!?])\s+')) ?? [];
        if (sentences.length > 2) {
          _rest = sentences.skip(2).join(' ');
          _pending = _Topic.detail;
          return '${sentences.take(2).join(" ")} ${t("Shall I explain the rest?", "ബാക്കി കൂടി പറയട്ടേ?")}';
        }
        return data.reason ??
            t('I can’t confirm why this crop fits yet.',
                'ഈ വിള ചേരുന്നതിന്റെ കാരണം ഇപ്പോൾ ഉറപ്പിക്കാനായില്ല.');
      case _Topic.action:
        if (data.planted != null) {
          _pending = _Topic.price;
          return [
            if (data.rain != null) data.rain!,
            '$label. ${sellingStep(crop!, ml)}',
            if (extraIdeas?.call().firstOrNull case final idea?)
              '${idea.name}. ${idea.action}',
            if (steps != null && steps.isNotEmpty) steps.values.first,
            t("Would you like me to check the price outlook?",
                "വില എങ്ങനെയാകുമെന്ന് നോക്കട്ടേ?")
          ].join(' ');
        }
        if (data.summary.trim().isEmpty) {
          return t(
              'I don’t have a crop choice for this plot yet. Is anything planted here?',
              'ഈ സ്ഥലത്ത് ഏത് വിള ചേരുമെന്ന് ഉറപ്പായിട്ടില്ല. ഇപ്പോൾ എന്തെങ്കിലും നട്ടിട്ടുണ്ടോ?');
        }
        if (crop != null && canCheckOffer?.call() == true) {
          return '${data.summary} ${askOffer(crop)}';
        }
        if (data.reason != null && crop != null) {
          _pending = _Topic.reason;
          return '${data.summary} ${t("Want to hear why?", "കാരണം പറയട്ടേ?")}';
        }
        _pending = _Topic.rain;
        return '${data.summary} ${t("Shall I check the rain forecast?", "മഴയുടെ കാര്യം നോക്കട്ടേ?")}';
    }
  }
}

/// Price-only references. Do not equate milled rice with paddy, or a
/// different grade, district or a forecast with the farmer's actual offer.
String? localMarketReply(Iterable<MarketPrice> rows, String commodity,
    String state, String district, bool ml, DateTime now) {
  final key = commodity.trim().toLowerCase();
  if (key.isEmpty || state.trim().isEmpty || district.trim().isEmpty) {
    return null;
  }
  final names = {
    key,
    if (key == 'paddy') 'paddy (dhan) common',
    if (key == 'tapioca' || key == 'cassava') 'cassava / tapioca',
  };
  final day = MarketPrice.indiaTime(now).toIso8601String().split('T').first;
  final today = DateTime.parse('${day}T00:00:00Z');
  MarketPrice? latest;
  for (final row in rows) {
    final date = row.observationDate;
    if (!row.validated ||
        row.state != state ||
        row.district != district ||
        !names.contains(row.crop.trim().toLowerCase()) ||
        row.kilogramPrice == null ||
        date == null ||
        row.mandi?.trim().isNotEmpty != true ||
        row.source?.toLowerCase().contains('agmarknet') != true ||
        RegExp('demo|synthetic|benchmark', caseSensitive: false)
            .hasMatch(row.source!)) {
      continue;
    }
    final observed = DateTime.tryParse('${date}T00:00:00Z');
    if (observed == null ||
        observed.toIso8601String().split('T').first != date ||
        observed.isAfter(today) ||
        today.difference(observed).inDays > 7) {
      continue;
    }
    if (row.isLiveAt(now)) return verifiedQuote([row], row.crop, ml);
    if (latest == null || date.compareTo(latest.observationDate!) > 0) {
      latest = row;
    }
  }
  if (latest == null) return null;
  final note = ml
      ? 'ഇന്നത്തെ വില ഉറപ്പിക്കാനായില്ല.'
      : 'I couldn’t verify today’s price.';
  return '$note ${latest.spokenPrice(ml: ml)}';
}

String? verifiedQuote(Iterable<MarketPrice> prices, String commodity, bool ml) {
  for (final row in prices) {
    if (!row.isLive ||
        row.crop.trim().toLowerCase() != commodity.trim().toLowerCase() ||
        row.mandi?.trim().isNotEmpty != true ||
        !row.price.isFinite ||
        row.price <= 0 ||
        !const {'kg', 'quintal', 'tonne'}
            .contains(row.unit.trim().toLowerCase())) {
      continue;
    }
    return row.spokenPrice(ml: ml);
  }
  return null;
}

bool stopVoice(String words) => const {
      'stop',
      'stop listening',
      'please stop',
      'നിർത്തൂ',
      'നിർത്തുക',
      'നിർത്തു',
      'നിർത്ത്',
      'nirthu',
      'nirthoo',
      'रुको',
      'बंद करो',
      'நிறுத்து',
      'ನಿಲ್ಲಿಸು',
      'ఆపు',
      'থামো',
      'थांबा',
      'રોકો',
      'ਰੁਕੋ',
      'رکو',
    }.contains(CropGuide.clean(words));

/// Ignore recognizer fragments copied directly from the loudspeaker.
bool replyEcho(String spoken, String heard) {
  String clean(String s) => normalizeIndicDigits(s)
      .toLowerCase()
      .replaceAll(RegExp(r'(?<=\d),(?=\d)'), '')
      .replaceAllMapped(RegExp(r'(\d+)\.([0-9]{1,2})(?!\d)'), (m) {
        final fraction = m[2]!.replaceFirst(RegExp(r'0+$'), '');
        return fraction.isEmpty ? m[1]! : '${m[1]} $fraction';
      })
      .replaceAll(RegExp(r'\b(?:rupees?|rs|per|point)\b|രൂപ|പോയിന്റ്'), ' ')
      .replaceAll(
          RegExp(r'\b(?:kilos?|kilograms?)\b|കിലോയ്ക്ക്|കിലോക്ക്|കിലോ'), ' kg ')
      .replaceAll(RegExp(r'[^\p{L}\p{M}\p{N}]+', unicode: true), ' ')
      .trim();
  if (stopVoice(heard)) return false;
  final words = clean(heard);
  return words.isEmpty || ' ${clean(spoken)} '.contains(' $words ');
}
