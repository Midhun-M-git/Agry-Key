import 'package:agrikey/utils/field_evidence.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('district data reconcile to DES and stay within Kerala', () {
    expect(districtEvidence.length, 14);
    expect(districtEvidence.values.fold<double>(0, (n, v) => n + v.netHa),
        closeTo(438277.521, .01));
    expect(surveyNote('Kerala', 'Palakkad', false), contains('74%'));
    expect(surveyNote('Kerala', 'Palakkad', false), contains('81174'));
    expect(surveyNote('Tamil Nadu', 'Palakkad', false), isEmpty);
  });
  test('water confirmations expire and unknown remains unknown', () {
    final now = DateTime.utc(2026, 12, 27);
    for (final v in [true, false, null]) {
      final record = {'at': now.toIso8601String(), 'water': v};
      expect(confirmedWater(record, now), v);
      expect(confirmedWater(record, now.add(const Duration(days: 30))), isNull);
      expect(confirmedWater(record, now.subtract(const Duration(days: 1))),
          isNull);
    }
    expect(confirmedWater(null, now), isNull);
  });
}
