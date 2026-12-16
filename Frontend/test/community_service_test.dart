import 'dart:convert';
import 'package:agrikey/services/community_service.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    SharedPreferences.setMockInitialValues({});
  });

  test('createPost fails closed on HTTP 401 and network errors', () async {
    final unauthClient = MockClient(
      (_) async => http.Response('{"detail":"Not authenticated"}', 401),
    );
    expect(
      await CommunityService.createPost(content: 'Test', client: unauthClient),
      isNull,
    );

    final offlineClient = MockClient(
      (_) async => throw http.ClientException('offline'),
    );
    expect(
      await CommunityService.createPost(content: 'Test', client: offlineClient),
      isNull,
    );

    final emptyListClient = MockClient(
      (_) async => http.Response('{"items":[]}', 200),
    );
    expect(await CommunityService.getPosts(client: emptyListClient), isEmpty);
  });

  test('createPost returns real UTF-8 server post on 201', () async {
    final okClient = MockClient(
      (_) async => http.Response.bytes(
        utf8.encode(jsonEncode({
          'id': 42,
          'author_id': 7,
          'author_name': 'രാമു',
          'content': 'വാഴ കൃഷി സംശയം',
          'district': 'Palakkad',
          'like_count': 0,
          'comment_count': 0,
          'liked_by_current_user': false,
        })),
        201,
        headers: {'content-type': 'application/json'},
      ),
    );

    final post = await CommunityService.createPost(
      content: 'വാഴ കൃഷി സംശയം',
      district: 'Palakkad',
      client: okClient,
    );
    expect(post, isNotNull);
    expect(post!.id, 42);
    expect(post.authorName, 'രാമു');
    expect(post.content, 'വാഴ കൃഷി സംശയം');
  });

  test('likePost returns false on failure and true only on 200', () async {
    final failClient = MockClient(
      (_) async => http.Response('error', 500),
    );
    expect(await CommunityService.likePost(1, client: failClient), isFalse);

    final offlineClient = MockClient(
      (_) async => throw http.ClientException('timeout'),
    );
    expect(await CommunityService.likePost(1, client: offlineClient), isFalse);

    final okClient = MockClient(
      (_) async => http.Response('{}', 200),
    );
    expect(await CommunityService.likePost(1, client: okClient), isTrue);
  });

  test('addComment fails closed on 401/offline and decodes UTF-8 on 201',
      () async {
    final unauthClient = MockClient(
      (_) async => http.Response('unauthorized', 401),
    );
    expect(
      await CommunityService.addComment(
        postId: 42,
        content: 'Reply',
        client: unauthClient,
      ),
      isNull,
    );

    final offlineClient = MockClient(
      (_) async => throw http.ClientException('offline'),
    );
    expect(
      await CommunityService.addComment(
        postId: 42,
        content: 'Reply',
        client: offlineClient,
      ),
      isNull,
    );

    final okClient = MockClient(
      (_) async => http.Response.bytes(
        utf8.encode(jsonEncode({
          'id': 9,
          'post_id': 42,
          'author_id': 3,
          'author_name': 'അനിൽ',
          'content': 'നല്ല ചോദ്യം',
        })),
        201,
        headers: {'content-type': 'application/json'},
      ),
    );
    final comment = await CommunityService.addComment(
      postId: 42,
      content: 'നല്ല ചോദ്യം',
      client: okClient,
    );
    expect(comment, isNotNull);
    expect(comment!.id, 9);
    expect(comment.content, 'നല്ല ചോദ്യം');
  });
}
