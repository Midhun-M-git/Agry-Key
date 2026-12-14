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

bool sameCrop(String? planted, String id, String name) =>
    planted != null &&
    [id, name]
        .any((s) => s.trim().toLowerCase() == planted.trim().toLowerCase());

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
