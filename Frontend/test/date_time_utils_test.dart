import 'package:agrikey/utils/date_time_utils.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('tryParseTimestamp', () {
    test('parses ISO timestamps with an explicit offset', () {
      final parsed = tryParseTimestamp('2026-12-17T08:00:00+05:30');

      expect(parsed, isNotNull);
      expect(parsed!.toUtc(), DateTime.utc(2026, 12, 17, 2, 30));
    });

    test('returns an existing DateTime without converting it', () {
      final timestamp = DateTime.utc(2026, 12, 17, 2, 30);

      expect(tryParseTimestamp(timestamp), same(timestamp));
    });

    test('returns null for absent, blank, non-string, or malformed values', () {
      expect(tryParseTimestamp(null), isNull);
      expect(tryParseTimestamp('  '), isNull);
      expect(tryParseTimestamp(42), isNull);
      expect(tryParseTimestamp('not a timestamp'), isNull);
    });
  });
}
