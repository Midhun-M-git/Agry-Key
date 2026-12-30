import 'package:agrikey/services/update_service.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('a verified proxy can supply an update during a GitHub API outage', () {
    const tag = 'v2.0.0-beta.242';
    const url =
        'https://github.com/Midhun-M-git/Agry-Key/releases/download/$tag/agrikey-latest.apk';
    const data = {'status': 'ok', 'latest_version': tag, 'download_url': url};
    expect(UpdateService.publishedApk(null, data, null), (tag, url));
    expect(UpdateService.publishedApk(null, data, 'v2.0.0-beta.243'), isNull);
    expect(
        UpdateService.publishedApk(null,
            {...data, 'download_url': 'https://invalid.example/app.apk'}, null),
        isNull);
    expect(
        UpdateService.publishedApk(
            null, {...data, 'latest_version': 'v2.0.0-beta.241'}, null),
        isNull);
    expect(
        UpdateService.publishedApk(
            null, {...data, 'status': 'unavailable'}, null),
        isNull);
    const release = {
      'tag_name': tag,
      'assets': [
        {
          'name': 'agrikey-latest.apk',
          'browser_download_url': url,
          'state': 'uploaded',
          'size': 123
        }
      ]
    };
    expect(UpdateService.publishedApk(release, null, null), (tag, url));
    expect(
        UpdateService.publishedApk({
          ...release,
          'assets': [
            {
              'name': 'agrikey-latest.apk',
              'browser_download_url': url,
              'size': 0,
              'state': 'starter'
            }
          ]
        }, null, null),
        isNull);
    expect(UpdateService.publishedApk({...release, 'draft': true}, null, null),
        isNull);
  });

  group('UpdateService.isNewerVersion for 2.0.0 beta releases', () {
    test('prompts existing v2.0.0 installs when v2.0.0-beta.<run> is published',
        () {
      expect(UpdateService.isNewerVersion('v2.0.0-beta.128', 'v2.0.0'), isTrue);
    });

    test('prompts default v2.0.0-beta builds when a numbered beta is published',
        () {
      expect(UpdateService.isNewerVersion('v2.0.0-beta.128', 'v2.0.0-beta'),
          isTrue);
    });

    test('prompts on subsequent numbered beta builds', () {
      expect(UpdateService.isNewerVersion('v2.0.0-beta.129', 'v2.0.0-beta.128'),
          isTrue);
      expect(UpdateService.isNewerVersion('v2.0.0-beta.129', 'v2.0.0-beta.129'),
          isFalse);
      expect(UpdateService.isNewerVersion('v2.0.0-beta.128', 'v2.0.0-beta.129'),
          isFalse);
    });

    test('allows upgrading from 2.0.0 beta to future stable v2.0.1', () {
      expect(UpdateService.isNewerVersion('v2.0.1', 'v2.0.0-beta.129'), isTrue);
    });
  });
}
