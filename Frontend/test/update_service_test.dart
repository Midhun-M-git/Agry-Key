import 'package:agrikey/services/update_service.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('UpdateService.isNewerVersion for 2.0.0 beta releases', () {
    test('prompts existing v2.0.0 installs when v2.0.0-beta.<run> is published', () {
      expect(UpdateService.isNewerVersion('v2.0.0-beta.128', 'v2.0.0'), isTrue);
    });

    test('prompts default v2.0.0-beta builds when a numbered beta is published', () {
      expect(UpdateService.isNewerVersion('v2.0.0-beta.128', 'v2.0.0-beta'), isTrue);
    });

    test('prompts on subsequent numbered beta builds', () {
      expect(UpdateService.isNewerVersion('v2.0.0-beta.129', 'v2.0.0-beta.128'), isTrue);
      expect(UpdateService.isNewerVersion('v2.0.0-beta.129', 'v2.0.0-beta.129'), isFalse);
      expect(UpdateService.isNewerVersion('v2.0.0-beta.128', 'v2.0.0-beta.129'), isFalse);
    });

    test('allows upgrading from 2.0.0 beta to future stable v2.0.1', () {
      expect(UpdateService.isNewerVersion('v2.0.1', 'v2.0.0-beta.129'), isTrue);
    });
  });
}
