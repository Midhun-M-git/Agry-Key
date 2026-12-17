/// Parses a timestamp from common persisted/API value types without throwing.
DateTime? tryParseTimestamp(Object? value) {
  if (value is DateTime) return value;
  if (value is! String) return null;

  final trimmed = value.trim();
  if (trimmed.isEmpty) return null;
  return DateTime.tryParse(trimmed);
}
