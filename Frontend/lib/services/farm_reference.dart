import 'dart:convert';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import '../core/api_config.dart';
import 'market_service.dart';

/// A season-specific policy comparison. Never a MarketPrice or a yield input.
class SupportPrice {
  final String name, malayalam;
  final int perQuintal;
  final bool supplyco;
  const SupportPrice(this.name, this.malayalam, this.perQuintal,
      {this.supplyco = false});

  // PIB 2260618 and 2269182. Match the commodity form, not a substring.
  static const _rates = {
    'paddy': SupportPrice('Common paddy', 'സാധാരണ നെല്ല്', 2441),
    'paddy (dhan) grade a':
        SupportPrice('Grade A paddy', 'ഗ്രേഡ് എ നെല്ല്', 2461),
    'groundnut':
        SupportPrice('Groundnut in shell', 'തോടോടുകൂടിയ നിലക്കടല', 7517),
    'ragi': SupportPrice('Ragi', 'റാഗി', 5205),
    'bajra': SupportPrice('Bajra', 'ബജ്റ', 2900),
    'maize': SupportPrice('Maize', 'ചോളം', 2410),
    'tur': SupportPrice('Tur', 'തുവര', 8450),
    'moong': SupportPrice('Moong', 'ചെറുപയർ', 8780),
    'urad': SupportPrice('Urad', 'ഉഴുന്ന്', 8200),
    'sunflower seed':
        SupportPrice('Sunflower seed', 'സൂര്യകാന്തി വിത്ത്', 8343),
    'soybean (yellow)': SupportPrice('Yellow soybean', 'മഞ്ഞ സോയാബീൻ', 5708),
    'sesamum': SupportPrice('Sesame', 'എള്ള്', 10346),
    'nigerseed': SupportPrice('Nigerseed', 'റാംതിൽ', 10152),
  };

  static String key(String crop) => switch (crop.trim().toLowerCase()) {
        'paddy(dhan) common' ||
        'paddy(common)' ||
        'paddy (dhan) common' ||
        'paddy (common)' ||
        'common paddy' ||
        'നെല്ല്' ||
        'nellu' ||
        'धान' ||
        'நெல்' ||
        'వరి' ||
        'ಭತ್ತ' =>
          'paddy',
        'groundnut in shell' ||
        'groundnut-in-shell' ||
        'groundnut with husk' ||
        'നിലക്കടല' ||
        'nilakkadala' ||
        'मूंगफली' ||
        'நிலக்கடலை' ||
        'వేరుశనగ' ||
        'ಕಡಲೆಕಾಯಿ' =>
          'groundnut',
        'sesame' => 'sesamum',
        'arhar' => 'tur',
        final value => value,
      };

  // Exclude straw, oil, kernels and raw pods from whole-crop comparisons.
  // Other crop searches keep the market screen's broad text search.
  static bool matches(String query, String result) {
    final requested = key(query);
    if (requested != 'paddy' && requested != 'groundnut') return true;
    final item = result.trim().toLowerCase();
    return key(item) == requested ||
        (requested == 'paddy' &&
            const {
              'paddy(fine/superfine/grade a)',
              'paddy (fine/superfine/grade a)',
              'paddy(dhan)',
              'paddy(dhan) grade a',
              'paddy(dhan) basmati',
              'paddy (dhan)',
              'paddy (dhan) grade a',
              'paddy (dhan) basmati'
            }.contains(item));
  }

  static SupportPrice? lookup(String state, String crop, DateTime now) {
    final day = MarketPrice.indiaTime(now);
    // Conservative review cut-off, not an assertion that centres are open.
    if (day.isBefore(DateTime.utc(2026, 10)) ||
        !day.isBefore(DateTime.utc(2027, 7)) ||
        state.trim().isEmpty) {
      return null;
    }
    final id = key(crop);
    // Kerala I&PRD 364118, 1 Dec 2026. State total already includes MSP.
    if (id == 'paddy' &&
        state.trim().toLowerCase() == 'kerala' &&
        !day.isBefore(DateTime.utc(2026, 12))) {
      return const SupportPrice('Paddy', 'നെല്ല്', 3100, supplyco: true);
    }
    return _rates[id];
  }

  String get source => supplyco ? 'Kerala I&PRD · 364118' : 'PIB · 2260618';
  String get url => supplyco
      ? 'https://pressrelease.kerala.gov.in/samsthnathalalist/eyJpdiI6IjJBcG1CWDQwd1d0bUtkWWIvdGVudkE9PSIsInZhbHVlIjoiK011S1d1MjhqdGFhR1B1aWExUWcydz09IiwibWFjIjoiZGQxNjY2ZTZjN2JmYzQzMTllZGZjNjBiY2RhNWMxMTI2YzEyNzQyNjQxMTExODRmNjc1MjQzY2VhODU2MDJjMSIsInRhZyI6IiJ9'
      : 'https://www.pib.gov.in/PressReleasePage.aspx?PRID=2260618&lang=2&reg=48';
  String get amount =>
      (perQuintal / 100).toStringAsFixed(perQuintal % 100 == 0 ? 0 : 2);
  String title(bool ml) => ml
      ? '$malayalam · ${supplyco ? "കേരള സംഭരണവില" : "കേന്ദ്ര താങ്ങുവില"} 2026–27'
      : '$name · ${supplyco ? "Kerala procurement" : "National MSP"} 2026–27';
  String advice(bool ml) => ml
      ? 'വാങ്ങുന്നയാളുടെ വില വേറെയാകാം. ${supplyco ? "സപ്ലൈകോയിൽ" : "സംഭരണ കേന്ദ്രത്തിൽ"} രജിസ്ട്രേഷനും ഗുണനിലവാരവും ഉറപ്പാക്കൂ.'
      : 'Buyer offers may differ. Check registration and grade with ${supplyco ? "Supplyco" : "the procurement centre"}.';
  String speak(bool ml) => ml
      ? '${title(true)}. കിലോയ്ക്ക് $amount രൂപ. ${advice(true)}'
      : '${title(false)}. $amount rupees per kilo. ${advice(false)}';
}

/// Historical data has its own type and storage, separate from mandi prices.
class FarmHistory {
  final String month, crop;
  final Map<String, double> perKg;
  FarmHistory(this.month, this.crop, this.perKg);
  static const _items = {
    'paddy': 'Paddy Local High Yielding',
    'groundnut': 'Groundnut With Husk'
  };

  static FarmHistory? parse(
      dynamic data, String crop, String district, DateTime now) {
    if (!_items.containsKey(crop) ||
        data is! Map ||
        data['crop'] != crop ||
        data['item'] != _items[crop] ||
        data['kind'] != 'farm_wholesale_monthly' ||
        data['state'] != 'Kerala' ||
        data['is_live'] != false ||
        data['rows'] is! List ||
        data['source'] is! String ||
        !(data['source'] as String)
            .startsWith('https://www.ecostat.kerala.gov.in/dataset/69?')) {
      return null;
    }
    final today = MarketPrice.indiaTime(now);
    for (final row in (data['rows'] as List).whereType<Map>()) {
      if (row['district'] != district) continue;
      final month = row['month'], values = row['taluk_inr_per_quintal'];
      if (month is! String ||
          !RegExp(r'^\d{4}-(0[1-9]|1[0-2])$').hasMatch(month) ||
          values is! Map) {
        continue;
      }
      final date = DateTime.parse('$month-01');
      final age = (today.year - date.year) * 12 + today.month - date.month;
      if (age < 1 || age > 12) continue;
      final rates = <String, double>{};
      for (final entry in values.entries) {
        final v = entry.value;
        if (entry.key is String &&
            (entry.key as String).trim().isNotEmpty &&
            v is num &&
            v.isFinite &&
            (crop == 'paddy'
                ? v >= 1000 && v <= 10000
                : v >= 1500 && v <= 30000)) {
          rates[entry.key] = v / 100;
        }
      }
      if (rates.isNotEmpty) return FarmHistory(month, crop, rates);
    }
    return null;
  }

  static Future<FarmHistory?> load(String state, String district, String words,
      {required bool refresh}) async {
    final crop = SupportPrice.key(words);
    if (state.trim().toLowerCase() != 'kerala' || !_items.containsKey(crop)) {
      return null;
    }
    final key = 'des69:${ApiConfig.baseUrl}:$crop:$district';
    final now = DateTime.now();
    FarmHistory? best;
    bool consider(String raw) {
      final candidate = parse(jsonDecode(raw), crop, district, now);
      if (candidate == null ||
          (best != null && best!.month.compareTo(candidate.month) > 0)) {
        return false;
      }
      best = candidate;
      return true;
    }

    try {
      consider(await rootBundle.loadString('assets/${crop}_des.json'));
    } catch (_) {}
    try {
      final prefs = await SharedPreferences.getInstance();
      final saved = prefs.getString(key);
      if (saved != null) consider(saved);
    } catch (_) {}
    if (!refresh) return best;
    try {
      final uri = Uri.parse(
          '${ApiConfig.baseUrl}/api/v1/market/farm-references?crop=$crop');
      final res = await http.get(uri).timeout(const Duration(seconds: 10));
      if (res.statusCode == 200 && res.bodyBytes.length <= 65536) {
        final raw = utf8.decode(res.bodyBytes);
        if (consider(raw)) {
          await (await SharedPreferences.getInstance()).setString(key, raw);
        }
      }
    } catch (_) {}
    return best;
  }

  String describe(bool ml) {
    final name = crop == 'paddy'
        ? (ml ? 'അത്യുത്പാദന നെല്ല്' : 'High-yielding paddy')
        : (ml ? 'തോടോടുകൂടിയ നിലക്കടല' : 'Groundnut with husk');
    final m = int.parse(month.substring(5));
    final months = ml
        ? 'ജനുവരി ഫെബ്രുവരി മാർച്ച് ഏപ്രിൽ മേയ് ജൂൺ ജൂലൈ ഓഗസ്റ്റ് സെപ്റ്റംബർ ഒക്ടോബർ നവംബർ ഡിസംബർ'
        : 'January February March April May June July August September October November December';
    final when = '${months.split(" ")[m - 1]} ${month.substring(0, 4)}';
    final rates = perKg.entries
        .map((e) =>
            '${e.key} ${e.value.toStringAsFixed(2)} ${ml ? "രൂപ" : "rupees"}')
        .join(', ');
    return ml
        ? 'പഴയ മൊത്തവില · $when. $name കിലോയ്ക്ക് $rates.'
        : 'Historical wholesale · $when. $name per kg, $rates.';
  }
}
