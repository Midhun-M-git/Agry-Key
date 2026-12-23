import 'package:flutter_test/flutter_test.dart';
import 'package:agrikey/utils/spoken_phone.dart';
import 'package:agrikey/services/voice_navigation_service.dart';

void main() {
  test('number words, native digits and dialing prefixes', () {
    for (final phrase in [
      '+91 98765 43210',
      '09876543210',
      'nine eight seven six five four three two one zero',
      'ഒൻപത് എട്ട് ഏഴ് ആറ് അഞ്ച് നാല് മൂന്ന് രണ്ട് ഒന്ന് പൂജ്യം',
      '൯൮൭൬൫൪൩൨൧൦',
      '௯௮௭௬௫௪௩௨௧௦',
      '९८७६५४३२१०'
    ]) {
      expect(spokenMobile(phrase), '9876543210', reason: phrase);
    }
  });
  test('do not guess incomplete or ambiguous numbers', () {
    for (final phrase in [
      '',
      'five',
      '987654321',
      '1234567890',
      '98765432100',
      '98765 or 43210',
      '9876543210 6789012345'
    ]) {
      expect(spokenMobile(phrase), isNull);
    }
  });
  test('farm concerns should not mute, repeat or open the market', () {
    for (final phrase in [
      'How do I stop pests?',
      'Will rain affect my harvest?',
      'What are the market prices for ginger?',
      'തക്കാളിയുടെ വില എത്ര?',
      'ഇന്ന് മഴ പെയ്യുമോ?',
      'Should I sell at these prices?',
      'What is the seed rate for rice?',
      'വീണ്ടും മഴ പെയ്യുമോ',
      'ഇപ്പോൾ വിൽക്കണോ'
    ]) {
      expect(
          VoiceNavigationService.parseCommand(phrase), VoiceCommand.askAdvisor,
          reason: phrase);
    }
    expect(VoiceNavigationService.parseCommand('stop!'),
        VoiceCommand.stopSpeaking);
    expect(VoiceNavigationService.parseCommand('ഒന്നുകൂടി പറയൂ'),
        VoiceCommand.repeat);
  });
}
