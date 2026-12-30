/// Convert decimal digits without stripping currency, signs or market units.
/// These blocks include the scripts used by the app's Indian languages.
String normalizeIndicDigits(String input) {
  const zeroes = [
    0x0660,
    0x06f0,
    0x0966,
    0x09e6,
    0x0a66,
    0x0ae6,
    0x0b66,
    0x0be6,
    0x0c66,
    0x0ce6,
    0x0d66,
    0x1c50,
    0xabf0,
  ];
  return String.fromCharCodes(input.runes.map((code) {
    if (code >= 0x660) {
      for (final zero in zeroes) {
        if (code >= zero && code < zero + 10) return 48 + code - zero;
      }
    }
    return code;
  }));
}
