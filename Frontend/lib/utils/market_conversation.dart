import '../services/market_service.dart';
import '../services/farm_reference.dart';
import 'farm_questions.dart';
import 'market_query.dart';
import 'spoken_amount.dart';
import 'indic_digits.dart';

typedef MarketTurn = Future<String> Function(bool offline);

/// Session-only, read-only. No utterances or amounts are sent with a refresh.
class MarketConversation {
  final Future<List<MarketPrice>> Function(String state, String district) load;
  final DateTime Function() clock;
  MarketConversation({this.load = _refresh, this.clock = DateTime.now});

  static Future<List<MarketPrice>> _refresh(String state, String district) =>
      const MarketService()
          .fetchMandiPrices(district, '', state: state)
          .timeout(const Duration(seconds: 3));

  List<MarketPrice> _available = [];
  List<MarketPrice> _choices = [];
  int _index = 0, _session = 0;
  double? _kg;
  bool _askedFare = false;
  bool get discussingQuote => _choices.isNotEmpty;
  String? _last;
  (String, String, String)? _scope;
  bool _ml = false;
  String _t(String en, String ml) => _ml ? ml : en;
  String get _today =>
      MarketPrice.indiaTime(clock()).toIso8601String().split('T').first;

  void clear() {
    _session++;
    _scope = null;
    _last = null;
    _available = [];
    _choices = [];
    _askedFare = false;
    _kg = null;
    _index = 0;
  }

  static final _rate = RegExp(
      r'(?:^| )(?:price|rate|വില|vila|भाव|दाम|कीमत|விலை|ధర|ಬೆಲೆ|দাম)(?: |$)|^how much (?:is|for) ');
  static final _weight = RegExp(
      r'^(?:what about |for |i have |എനിക്ക് )?(.+?)\s*(kg|kilos?|kilograms?|കിലോ|കിലോയ്ക്ക്|കിലോക്ക്|किलो|கிலோ|quintals?|ക്വിന്റൽ|क्विंटल)(?: എത്ര| ഉണ്ട്)?$');
  static final _fare = RegExp(
      r'^(?:transport(?: cost)?|travel|fare|വണ്ടിക്കൂലി|വണ്ടി കൂലി|യാത്രാച്ചെലവ്|vandikkooli|भाड़ा|किराया|வண்டி வாடகை) (?:₹\s*)?(.+?)(?: rupees?| രൂപ| rupa| रुपये| ரூபாய்)?$');
  static double? _number(String value) {
    final raw = SpokenAmount.normalize(value.trim());
    if (!RegExp(r'^\d{1,7}(?:\.\d{1,2})?$').hasMatch(raw)) return null;
    return double.tryParse(raw);
  }

  MarketTurn? prepare(String words, String state, String district, bool ml) {
    final q = normalizeIndicDigits(words.toLowerCase())
        .replaceAll(RegExp(r'\s+'), ' ')
        .trim()
        .replaceFirst(RegExp(r'[?.!।]+$'), '')
        .trim();
    final scope = (state, district, _today);
    if (_scope != scope) clear();
    _ml = ml;
    MarketTurn say(String answer) {
      _last = answer;
      return (_) async => answer;
    }

    if (_last != null &&
        const {
          'repeat',
          'say that again',
          'വീണ്ടും',
          'ഒന്നുകൂടി',
          'വീണ്ടും പറയൂ'
        }.contains(q)) {
      return say(_last!);
    }
    if (_choices.isNotEmpty) {
      if (const {
        'where else',
        'another market',
        'next market',
        'next',
        'വേറെ എവിടെ',
        'അടുത്ത വിപണി',
        'അടുത്തത്',
        'vere evide',
        'और कहाँ',
        'அடுத்த சந்தை'
      }.contains(q)) {
        var next = _index + 1;
        if (q != 'next' && q != 'അടുത്തത്') {
          final place = _choices[_index].mandi!.trim().toLowerCase();
          while (next < _choices.length &&
              _choices[next].mandi!.trim().toLowerCase() == place) {
            next++;
          }
        }
        if (next >= _choices.length) {
          return say(_t('No more matching markets here. Check another buyer.',
              'വേറെ വിപണി വില കിട്ടിയില്ല. മറ്റൊരു വാങ്ങുന്നയാളോടും ചോദിക്കൂ.'));
        }
        _index = next;
        _askedFare = false;
        _kg = null;
        return say(_describe());
      }
      final weight =
          _weight.firstMatch(_kg == null && _number(q) != null ? '$q kg' : q);
      final cash =
          q.replaceFirst(RegExp(r' (?:rupees?|രൂപ|रुपये|ரூபாய்)$'), '');
      final fare = _fare.firstMatch(
          _askedFare && _number(cash) != null ? 'transport $cash' : q);
      if (weight != null || fare != null) {
        final quote = _choices[_index];
        final perKg = switch (quote.unit.toLowerCase()) {
          'kg' => quote.price,
          'quintal' => quote.price / 100,
          'tonne' => quote.price / 1000,
          _ => null
        };
        if (perKg == null) {
          return say(_t(
              'This quote has no confirmed weight. Ask for the price per kilo.',
              'തൂക്കം വ്യക്തമല്ല. കിലോ വില ചോദിക്കൂ.'));
        }
        double trip = 0;
        if (weight != null) {
          _kg = null;
          _askedFare = false;
          final n = _number(weight[1]!);
          final kg = (n ?? 0) *
              (const {'quintal', 'quintals', 'ക്വിന്റൽ', 'क्विंटल'}
                      .contains(weight[2])
                  ? 100
                  : 1);
          if (kg <= 0 || kg > 1000000) {
            return say(_t(
                'Say one weight in kilos.', 'കിലോയിൽ ഒരു തൂക്കം മാത്രം പറയൂ.'));
          }
          _kg = kg;
          _askedFare = true;
        } else {
          final n = _number(fare![1]!);
          if (n == null || n > 1000000) {
            return say(_t('Say one total transport cost in rupees.',
                'ആകെ വണ്ടിക്കൂലി രൂപയിൽ പറയൂ.'));
          }
          if (_kg == null) {
            return say(_t('First say the weight in kilos.',
                'ആദ്യം തൂക്കം കിലോയിൽ പറയൂ.'));
          }
          trip = n;
          _askedFare = false;
        }
        final gross = (_kg! * perKg * 100).round() / 100;
        final amount = (gross - trip).toStringAsFixed(2);
        final basis = '${quote.mandi}, ${quote.observationDate}, ${_kg!} kg';
        if (trip > gross) {
          final loss = (trip - gross).toStringAsFixed(2);
          return say(_t(
              '$basis. Transport alone costs ₹$loss more than the sale. Ask for a closer buyer before travelling.',
              '$basis. വണ്ടിക്കൂലി മാത്രം വിൽപന തുകയേക്കാൾ $loss രൂപ കൂടുതലാണ്. അടുത്തുള്ള വാങ്ങുന്നയാളോട് വില ചോദിക്കൂ.'));
        }
        return say(fare == null
            ? _t(
                '$basis. About ₹$amount before costs. Say transport and the total fare.',
                '$basis. ചെലവിന് മുമ്പ് ഏകദേശം $amount രൂപ. വണ്ടിക്കൂലി എത്രയെന്ന് പറയൂ.')
            : _t(
                '$basis. About ₹$amount after ₹$trip transport, before other costs. Confirm the buyer’s price.',
                '$basis. $trip രൂപ വണ്ടിക്കൂലി കഴിഞ്ഞാൽ ഏകദേശം $amount രൂപ. മറ്റു ചെലവുകൾ കുറച്ചിട്ടില്ല. വില ഉറപ്പാക്കൂ.'));
      }
    }
    final report = const {
      'market report',
      'daily market report',
      'what prices do you have',
      'market prices today',
      'വിപണി വിവരം',
      'വിപണി വിലകൾ',
      'ഇന്നത്തെ വിപണി വിലകൾ',
      'मंडी रिपोर्ट',
      'சந்தை நிலவரம்'
    }.contains(q);
    final subject =
        q.replaceFirst(RegExp(r'^(?:what about|how about|and|പിന്നെ) '), '');
    final crop = marketCropQuery(subject);
    final follow = _available.any((p) => _sameCrop(crop, p.crop));
    final named = FarmQuestions.intent(words) == null &&
        _rate.hasMatch(q) &&
        crop.toLowerCase() != q &&
        !RegExp(r'\d|(?:^| )(?:my|your|it|left|income|cost|yield|buyer|market|today|profit|rain|price|rate|transport|msp|support|പറയൂ|ഇന്ന്)(?: |$)')
            .hasMatch(crop.toLowerCase());
    if ((!report && !follow && !named) ||
        state.trim().isEmpty ||
        district.trim().isEmpty) {
      clear();
      return null;
    }
    final reuse = follow ? _available : <MarketPrice>[];
    clear();
    _scope = scope;
    final session = _session;
    return (offline) async {
      final rows = [...reuse];
      if (rows.isEmpty) {
        final saved = DistrictPriceCache.read(state, district, '');
        if (!offline) {
          try {
            rows.addAll(await load(state, district));
          } catch (_) {/* use saved quotes */}
        }
        rows.addAll(await saved);
      }
      if (_session != session || _today != scope.$3) {
        return _t('Ask again for a current price.', 'വില വീണ്ടും ചോദിക്കൂ.');
      }
      final cutoff = MarketPrice.indiaTime(clock())
          .subtract(const Duration(days: 7))
          .toIso8601String()
          .split('T')
          .first;
      final unique =
          <(String, String, String?, String?, String), MarketPrice>{};
      for (final p in rows) {
        final date = p.observationDate;
        if (!p.validated ||
            p.district != district ||
            p.state != state ||
            date == null ||
            date.compareTo(cutoff) < 0 ||
            date.compareTo(_today) > 0 ||
            p.source?.trim().isNotEmpty != true ||
            p.mandi?.trim().isNotEmpty != true ||
            p.crop.trim().isEmpty ||
            !p.price.isFinite ||
            p.price <= 0) {
          continue;
        }
        final key = (p.crop, p.mandi!, p.grade, p.variety, p.unit);
        final prior = unique[key];
        if (prior == null || date.compareTo(prior.observationDate!) > 0) {
          unique[key] = p;
        }
      }
      _available = unique.values.toList()
        ..sort((a, b) {
          final byDay = b.observationDate!.compareTo(a.observationDate!);
          return byDay != 0 ? byDay : a.mandi!.compareTo(b.mandi!);
        });
      if (_available.isEmpty) {
        return _last = _t(
            'No recent $district prices here. Connect once to save the district report.',
            '$district ജില്ലയിലെ പുതിയ വിലയില്ല. ഇന്റർനെറ്റ് കിട്ടുമ്പോൾ വിപണി തുറക്കൂ.');
      }
      if (!report) {
        _choices = _available.where((p) => _sameCrop(crop, p.crop)).toList();
      }
      if (_choices.isNotEmpty) return _last = _describe();
      final latest = _available.first.observationDate;
      final names = _available
          .where((p) => p.observationDate == latest)
          .map((p) => p.crop)
          .toSet()
          .take(4)
          .join(', ');
      final missing = report
          ? ''
          : _t('No matching quote for $crop. ', '$crop വില കിട്ടിയില്ല. ');
      return _last =
          '$missing$district, $latest. $names. ${_t('Which crop?', 'ഏത് വിള വേണം?')}';
    };
  }

  static bool _sameCrop(String query, String name) {
    final key = SupportPrice.key(query);
    // Only merge known synonyms. Green banana, banana, onion greens,
    // processed products and by-products remain separate commodities.
    String label(String value) => switch (
            value.toLowerCase().replaceAll(RegExp(r'\s*\(\s*'), '(').trim()) {
          'bhindi(ladies finger)' || 'ladies finger' || 'okra' => 'bhindi',
          'cucumbar(kheera)' || 'cucumber(kheera)' || 'kheera' => 'cucumber',
          'french beans(frasbean)' => 'french beans',
          'brinjal' || 'eggplant' => 'brinjal',
          'ginger(green)' => 'green ginger',
          final label => label
        };
    return label(name) == label(query) ||
        ((key == 'paddy' || key == 'groundnut') &&
            SupportPrice.matches(query, name));
  }

  String _describe() {
    final quote = _choices[_index];
    final hint = _index + 1 < _choices.length
        ? _t(' Say next for another quote.',
            ' വേറെ വിലയ്ക്ക് അടുത്തത് എന്ന് പറയൂ.')
        : '';
    return '${quote.spokenPrice(ml: _ml)}.$hint${quote.kilogramPrice == null ? '' : _t(' How many kilos?', ' എത്ര കിലോ?')}';
  }
}
