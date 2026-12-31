/// Parse only a complete number. Never extract money from free conversation.
/// Each scale may appear once, in decreasing Indian place-value order.
class SpokenAmount {
  static final _small = <String, int>{
    for (final line in [
      'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen',
      'പൂജ്യം ഒന്ന് രണ്ട് മൂന്ന് നാല് അഞ്ച് ആറ് ഏഴ് എട്ട് ഒമ്പത് പത്ത് പതിനൊന്ന് പന്ത്രണ്ട് പതിമൂന്ന് പതിനാല് പതിനഞ്ച് പതിനാറ് പതിനേഴ് പതിനെട്ട് പത്തൊമ്പത്',
      'शून्य एक दो तीन चार पांच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस',
    ])
      for (final e in line.split(' ').indexed) e.$2: e.$1,
    for (final line in [
      'twenty thirty forty fifty sixty seventy eighty ninety',
      'ഇരുപത് മുപ്പത് നാൽപ്പത് അമ്പത് അറുപത് എഴുപത് എൺപത് തൊണ്ണൂറ്',
      'बीस तीस चालीस पचास साठ सत्तर अस्सी नब्बे'
    ])
      for (final e in line.split(' ').indexed) e.$2: (e.$1 + 2) * 10,
    'ഒരു': 1,
    'പത്തു': 10,
    'ഒൻപത്': 9,
    'നാല്പത്': 40,
    'മുപ്പതു': 30,
    'ഇരുപതു': 20,
    'muppathu': 30,
    'മുപ്പത്തഞ്ച്': 35,
    'ഇരുപത്തഞ്ച്': 25,
    'പതിനായിരം': 10000,
    'ആയിരം': 1000,
    'രണ്ടായിരം': 2000,
    'മൂവായിരം': 3000,
    'നാലായിരം': 4000,
    'അയ്യായിരം': 5000,
    'ആറായിരം': 6000,
    'ഏഴായിരം': 7000,
    'എണ്ണായിരം': 8000,
    'ഒമ്പതിനായിരം': 9000,
    'ഇരുപതിനായിരം': 20000,
    'അമ്പതിനായിരം': 50000,
    'നൂറ്': 100,
    'നൂറു': 100,
    'ഇരുനൂറ്': 200,
    'മുന്നൂറ്': 300,
    'നാനൂറ്': 400,
    'അഞ്ഞൂറ്': 500,
    'അറുനൂറ്': 600,
    'എഴുനൂറ്': 700,
    'എണ്ണൂറ്': 800,
    'തൊള്ളായിരം': 900,
    'पाँच': 5,
    'छः': 6,
    'पच्चीस': 25,
    'पैंतीस': 35,
    'पैंतालीस': 45,
    'पचपन': 55,
  };
  static final _tens =
      'twenty thirty forty fifty sixty seventy eighty ninety'.split(' ');
  static final _ones =
      'zero one two three four five six seven eight nine'.split(' ');

  static int? _pair(String text) {
    final exact = _small[text];
    if (exact != null) return exact;
    final parts = text.split(RegExp(r'[ -]'));
    if (parts.length != 2 ||
        !_tens.contains(parts.first) ||
        _ones.indexOf(parts.last) < 1) {
      return null;
    }
    return _small[parts.first]! + _small[parts.last]!;
  }

  static int? whole(String words) {
    final text = words.trim().toLowerCase().replaceAll(RegExp(r'\s+'), ' ');
    if (text.isEmpty || text.length > 120) return null;
    final exact = _pair(text);
    if (exact != null) return exact;
    var rest = text;
    var total = 0;
    for (final (unit, scale) in [
      ('lakh|lakhs|ലക്ഷം|ലക്ഷത്തി|लाख', 100000),
      ('thousand|ആയിരം|ആയിരത്തി|हजार|हज़ार', 1000),
      ('hundred|നൂറ്|നൂറു|നൂറ്റി|सौ', 100),
    ]) {
      final m = RegExp('^(.+?) (?:$unit)' r'(?: (.+))?$').firstMatch(rest);
      if (m == null) continue;
      final n = _pair(m[1]!);
      if (n == null || n <= 0 || n > (scale == 100 ? 9 : 99)) return null;
      total += n * scale;
      if (m[2] == null) return total;
      rest = m[2]!;
      if (rest.startsWith('and ')) rest = rest.substring(4);
      final tail = _pair(rest);
      if (tail != null) return tail > 0 && tail < scale ? total + tail : null;
    }
    // Common joined Malayalam thousands followed by the hundreds.
    final split = RegExp(r'^(.+ായിരത്തി|ആയിരത്തി) (.+)$').firstMatch(rest);
    if (split != null) {
      final high = _small[split[1]!.replaceFirst(RegExp(r'ത്തി$'), 'ം')];
      final low = _pair(split[2]!);
      if (high != null &&
          high >= 1000 &&
          low != null &&
          low > 0 &&
          low < 1000 &&
          total % 100000 == 0) {
        return total + high + low;
      }
    }
    return null;
  }

  /// Preserve the original unit so the receiving prompt validates it.
  static String normalize(String text) {
    final match = RegExp(
            r'^(.+?) (rupees?|രൂപ|rupa|roopa|रुपये|रुपए|kg|kilos?|kilograms?|കിലോ|किलो|litres?|liters?|ലിറ്റർ|eggs?|മുട്ട)$')
        .firstMatch(text);
    final raw = match?[1] ?? text;
    final number = whole(raw);
    if (number == null && !RegExp(r'^\d+(?:\.\d{1,2})?$').hasMatch(raw)) {
      return text;
    }
    final unit = switch (match?[2]) {
      'रुपये' || 'रुपए' || 'rupa' || 'roopa' => 'rupees',
      'किलो' => 'kg',
      final value => value
    };
    return [number?.toString() ?? raw, if (unit != null) unit].join(' ');
  }
}
