import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:ithute_market_research/features/administrators/admin_bloc.dart';
import 'package:ithute_market_research/main.dart';
import 'package:ithute_market_research/research_bloc.dart';
import 'package:ithute_market_research/welcome.dart';
import 'package:shared_preferences/shared_preferences.dart';

const staff = {
  'email': 'staff@example.com',
  'must_change_password': true,
  'can_manage_admins': false,
};

void main() {
  test('saving blocks repeat submissions and refresh, and denial clears the list', () async {
    final response = Completer<http.Response>();
    var calls = 0;
    final repo = ResearchRepository(client: MockClient((request) async {
      calls++;
      if (request.method == 'POST') return response.future;
      return http.Response('{}', 403);
    }));
    final bloc = AdminBloc(repo);
    final done = bloc.stream.firstWhere((s) => s.created != null);
    const submit = AdminSubmitted('staff@example.com', 'temporary-password');
    bloc
      ..add(const AdminFormToggled())
      ..add(submit)
      ..add(submit)
      ..add(const AdminListRequested());
    await Future<void>.delayed(Duration.zero);
    response.complete(http.Response(jsonEncode(staff), 201));
    final result = await done;
    expect(calls, 1);
    expect(result.accounts.single.pending, isTrue);
    expect(result.editing, isFalse);
    final denied = bloc.stream.firstWhere((s) => s.error != null);
    bloc.add(const AdminListRequested());
    expect((await denied).accounts, isEmpty);
    await bloc.close();
    repo.close();
  });

  for (final width in [320.0, 900.0, 1440.0]) {
    testWidgets('administrator directory and registration at $width', (tester) async {
      tester.view.physicalSize = Size(width, 1050);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      SharedPreferences.setMockInitialValues({FirstVisit.preferenceKey: true});
      final writes = <Object>[];
      var reads = 0;
      final repo = ResearchRepository(client: MockClient((request) async {
        if (request.url.path.endsWith('/options')) {
          return http.Response('{"districts":[],"campuses":[],"courses":[]}', 200);
        }
        if (request.url.path.endsWith('/summary')) {
          return http.Response('{"can_manage_admins":true,"total":0}', 200);
        }
        expect(request.url.path, '/api/market-research/admin/accounts');
        if (request.method == 'POST') {
          writes.add(jsonDecode(request.body));
          if (writes.length == 1) return http.Response('{}', 409);
          return http.Response(jsonEncode(staff), 201);
        }
        reads++;
        return http.Response('{"items":[{"email":"owner@example.com","can_manage_admins":true}]}', 200);
      }));
      await tester.pumpWidget(TutorApp(repository: repo));
      await tester.pumpAndSettle();
      Future<void> tap(Finder finder) async {
        await tester.ensureVisible(finder);
        await tester.pumpAndSettle();
        await tester.tap(finder);
        await tester.pumpAndSettle();
      }

      await tap(find.text('Admin'));
      expect(reads, 0);
      if (width < 900) await tap(find.byTooltip('Open navigation'));
      await tap(find.byKey(const ValueKey('nav-administrators')));
      expect(find.text('owner@example.com'), findsOneWidget);
      expect(reads, 1);
      await tap(find.byIcon(Icons.refresh_rounded));
      expect(reads, 2);
      if (width < 900) {
        expect(find.text('Register admin'), findsNothing);
        expect(writes, isEmpty);
        return;
      }
      await tap(find.text('Register admin'));
      final fields = find.byType(TextFormField);
      final save = find.text('Create administrator');
      await tester.enterText(fields.at(0), 'owner@example.com');
      await tester.enterText(fields.at(1), 'temporary-password');
      await tap(find.byTooltip('Show password'));
      expect(find.byTooltip('Hide password'), findsOneWidget);
      await tap(save);
      expect(find.text('Passwords do not match.'), findsOneWidget);
      expect(writes, isEmpty);
      await tester.enterText(fields.at(2), 'temporary-password');
      await tap(save);
      expect(find.textContaining('already uses'), findsOneWidget);
      await tester.enterText(fields.at(0), ' staff@example.com ');
      await tap(save);
      expect(writes.last, {'email': 'staff@example.com', 'temporary_password': 'temporary-password'});
      expect(find.text('Password change required'), findsOneWidget);
      expect(find.text('staff@example.com'), findsOneWidget);
      expect(fields, findsNothing);
      await tap(find.text('Register admin'));
      expect(find.text('temporary-password'), findsNothing);
      await tap(find.text('Cancel'));
      expect(fields, findsNothing);
      expect(tester.takeException(), isNull);
    }, variant: TargetPlatformVariant.only(TargetPlatform.linux));
  }
}
