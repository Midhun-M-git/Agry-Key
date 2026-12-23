/// Accept only an unambiguous Indian mobile number, never a partial transcript.
String? spokenMobile(String transcript) {
  const words = [
    'zero one two three four five six seven eight nine',
    'പൂജ്യം ഒന്ന് രണ്ട് മൂന്ന് നാല് അഞ്ച് ആറ് ഏഴ് എട്ട് ഒമ്പത്',
    'பூஜ்ஜியம் ஒன்று இரண்டு மூன்று நான்கு ஐந்து ஆறு ஏழு எட்டு ஒன்பது',
    'സീറോ വൺ ടു ത്രീ ഫോർ ഫൈവ് സിക്സ് സെവൻ എയ്റ്റ് നയൻ',
  ];
  final digits = <String, String>{
    'ഒൻപത്': '9',
    'രണ്ടു': '2',
    'അഞ്ചു': '5',
    'பூஜ்யம்': '0'
  };
  for (final line in words) {
    final names = line.split(' ');
    for (var i = 0; i < 10; i++) {
      digits[names[i]] = i.toString();
    }
  }
  final text = transcript
      .toLowerCase()
      .trim()
      .replaceFirst(RegExp(r'^\+'), '')
      .replaceAllMapped(RegExp('[൦-൯௦-௯०-९]'),
          (m) => (m[0]!.codeUnitAt(0) % 16 - 6).toString());
  final number =
      text.split(RegExp(r'[\s(),.-]+')).map((w) => digits[w] ?? w).join();
  return RegExp(r'^(?:91|0)?([6-9][0-9]{9})$').firstMatch(number)?.group(1);
}
