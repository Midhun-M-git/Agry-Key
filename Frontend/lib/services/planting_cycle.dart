import 'package:shared_preferences/shared_preferences.dart';

String? plantedCrop(SharedPreferences prefs, String key, String? reported) {
  final state = prefs.get(key);
  final value = switch (state) {
    false => null,
    true => prefs.getString('${key}_crop_id') ?? reported,
    String id => id,
    _ => reported,
  };
  return value == null || value.trim().isEmpty ? null : value.trim();
}

// Only for planting identity. Milled rice and paddy prices stay separate.
String canonicalCrop(String value) {
  final key = value.trim().toLowerCase().replaceAll(RegExp(r'[\s_()-]+'), '');
  return const {
        'rice': 'paddy',
        'paddycommon': 'paddy',
        'banananendran': 'banana',
        'nendran': 'banana',
        'cassava/tapioca': 'tapioca',
        'gingergreen': 'ginger',
        'vegetable': 'vegetables',
        'paddydhancommon': 'paddy',
        'paddyrice': 'paddy',
        'നെല്ല്': 'paddy',
        'plantain': 'banana',
        'bananas': 'banana',
        'വാഴ': 'banana',
        'cassava': 'tapioca',
        'കപ്പ': 'tapioca',
        'peanut': 'groundnut',
        'നിലക്കടല': 'groundnut',
        'ഇഞ്ചി': 'ginger',
        'തെങ്ങ്': 'coconut',
        'പച്ചക്കറികൾ': 'vegetables',
      }[key] ??
      key;
}

bool sameCrop(String? planted, String id, String name) {
  if (planted == null || planted.trim().isEmpty) return false;
  final crop = canonicalCrop(planted);
  return canonicalCrop(id) == crop || canonicalCrop(name) == crop;
}

String? declaredPlanting(String text) {
  final statement = text.trim().replaceFirst(RegExp(r'[.!]+$'), '');
  if (statement.contains('?')) return null;
  final match = RegExp(
              r"^i (?:have )?(?:already )?(?:planted|sowed|sown|am growing) (.+)$",
              caseSensitive: false)
          .firstMatch(statement) ??
      RegExp(r'^\u0d1e\u0d3e\u0d7b (.+) (?:\u0d28\u0d1f\u0d4d\u0d1f\u0d41|\u0d35\u0d3f\u0d24\u0d1a\u0d4d\u0d1a\u0d41)$')
          .firstMatch(statement);
  return match?.group(1)?.trim();
}
