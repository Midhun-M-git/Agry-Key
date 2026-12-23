import 'package:agrikey/services/tts_service.dart';
import 'package:agrikey/utils/soil_voice.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('local soil requests work without treating crop questions as commands',
      () {
    for (final text in [
      'Check my soil!',
      'check soil again',
      'മണ്ണ് പരിശോധിക്കൂ',
      'മണ്ണ് നോക്കൂ'
    ]) {
      expect(SoilVoice.requested(text), isTrue);
    }
    expect(SoilVoice.requested('Is the soil good for paddy?'), isFalse);
  });

  test('spoken soil help distinguishes maps, missing data and failed refresh',
      () {
    const missing = {
      'agronomic_missing_evidence': ['soil_ph']
    };
    expect(SoilVoice.message(missing, true), contains('ടൈപ്പ് ചെയ്യേണ്ട'));
    const mapped = {
      'telemetry': {
        'soilgrids': {'ph_level': 6.2}
      }
    };
    expect(SoilVoice.message(mapped, false), contains('map estimate'));
    expect(SoilVoice.message(mapped, false, failed: true),
        isNot(contains('map estimate')));
    expect(SoilVoice.message({}, false), contains('couldn’t confirm'));
  });

  testWidgets(
      'Malayalam text goes to the Malayalam speech engine and mute is respected',
      (tester) async {
    const channel = MethodChannel('flutter_tts');
    final messenger = tester.binding.defaultBinaryMessenger;
    final calls = <MethodCall>[];
    messenger.setMockMethodCallHandler(channel, (call) async {
      calls.add(call);
      if (call.method == 'isLanguageAvailable') return true;
      return 1;
    });
    final muted = TTSService.isMuted;
    addTearDown(() {
      TTSService.isMuted = muted;
      messenger.setMockMethodCallHandler(channel, null);
    });
    TTSService.isMuted = false;
    await TTSService.speak('മണ്ണ് പരിശോധിക്കൂ', language: 'ml');
    expect(calls.firstWhere((call) => call.method == 'setLanguage').arguments,
        'ml-IN');
    TTSService.isMuted = true;
    await TTSService.speak('മണ്ണ് പരിശോധിക്കൂ', language: 'ml');
    expect(calls.where((call) => call.method == 'speak'), hasLength(1));
  });
}

