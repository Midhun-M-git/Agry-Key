import 'crop_guide.dart';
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

enum _Topic { rain, price, action, reason, today, detail }

class PlotDialogue {
  final PlotVoiceData Function() read;
  final bool ml;
  PlotDialogue(this.read, this.ml, {this.quote});
  final Future<String?> Function(String)? quote;
  String? _requestedCrop;
  Future<String> resolve(String fallback) async {
    final name = _requestedCrop;
    _requestedCrop = null;
    if (name == null || quote == null) return fallback;
    try {
      final value = await quote!(name).timeout(const Duration(seconds: 5));
      final current = read();
      if ((current.planted ?? current.suggested) == name &&
          value != null &&
          value.trim().isNotEmpty) {
        return value;
      }
    } catch (_) {
      // Keep unavailable quotes distinct from model forecasts.
    }
    return fallback;
  }

  _Topic? _pending;
  bool get awaitingAnswer => _pending != null;
  String? _subject;
  String? _rest;
  String t(String en, String mal) => ml ? mal : en;
  void clear() {
    _pending = null;
    _subject = null;
    _rest = null;
  }

  static const _yes = {
    'yes',
    'yes please',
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
    'parayu'
  };
  static const _no = {'no', 'no thanks', 'വേണ്ട', 'ഇല്ല', 'venda'};
  bool shortFollowUp(String words) =>
      _pending != null &&
      (_yes.contains(CropGuide.clean(words)) ||
          _no.contains(CropGuide.clean(words)));
  String? answer(String words) {
    _requestedCrop = null;
    final q = CropGuide.clean(words);
    final pending = _pending;
    _pending = null;
    final yes = _yes.contains(q);
    if (pending != null && _no.contains(q)) {
      return t('Okay. What else would you like to ask?',
          'ശരി. വേറെ എന്താണ് അറിയേണ്ടത്?');
    }
    final data = read();
    final crop = data.planted ?? data.suggested;
    _Topic? topic;
    final named = crop?.trim().toLowerCase();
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
    } else if (RegExp(
                r'^(what now|what should i do|my farm|എന്ത് ചെയ്യണം|എന്തു ചെയ്യണം|എന്റെ കൃഷി)$')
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
    switch (topic) {
      case _Topic.today:
        if (crop == null) {
          return t('Which crop do you want a price for?',
              'ഏത് വിളയുടെ വിലയാണ് അറിയേണ്ടത്?');
        }
        _requestedCrop = crop;
        return t('I couldn’t verify today’s price for $crop here.',
            '$crop ഇന്നത്തെ വില ഇവിടെ ഉറപ്പിക്കാനായില്ല.');
      case _Topic.rain:
        return data.rain ??
            t('I don’t have a fresh rain forecast for this plot.',
                'ഈ സ്ഥലത്തെ പുതിയ മഴ പ്രവചനം കിട്ടിയിട്ടില്ല.');
      case _Topic.price:
        if (crop == null) {
          return t('Which crop do you want a price for?',
              'ഏത് വിളയുടെ വിലയാണ് അറിയേണ്ടത്?');
        }
        return data.price == null
            ? t('I can’t verify a price forecast for $crop. Check a local buyer’s offer before deciding.',
                '$crop വില എത്രയാകുമെന്ന് ഉറപ്പില്ല. തീരുമാനിക്കും മുമ്പ് നാട്ടിലെ വാങ്ങുന്നവരോട് വില ചോദിക്കൂ.')
            : '$crop. ${data.price}';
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
          return '$crop. ${sellingStep(crop!, ml)} ${t("Would you like me to check the price outlook?", "വില എങ്ങനെയാകുമെന്ന് നോക്കട്ടേ?")}';
        }
        if (data.summary.trim().isEmpty) {
          return t(
              'I don’t have a crop choice for this plot yet. Is anything planted here?',
              'ഈ സ്ഥലത്ത് ഏത് വിള ചേരുമെന്ന് ഉറപ്പായിട്ടില്ല. ഇപ്പോൾ എന്തെങ്കിലും നട്ടിട്ടുണ്ടോ?');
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

/// Ignore recognizer fragments copied directly from the loudspeaker.
bool replyEcho(String spoken, String heard) {
  String clean(String s) => s
      .toLowerCase()
      .replaceAll(RegExp(r'[^\p{L}\p{M}\p{N}]+', unicode: true), ' ')
      .trim();
  final words = clean(heard);
  return words.isEmpty || ' ${clean(spoken)} '.contains(' $words ');
}
