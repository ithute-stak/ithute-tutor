import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:ithute_market_research/core/theme/ithute_theme.dart';
import 'package:ithute_market_research/features/administrators/admin_bloc.dart';
import 'package:ithute_market_research/features/administrators/administrators_page.dart';
import 'package:ithute_market_research/research_bloc.dart';

const owner = {'email': 'owner@example.com', 'can_manage_admins': true};
const staff = {'email': 'staff@example.com', 'access_revision': 2, 'suspended': false};
const paused = {
  'email': 'staff@example.com',
  'suspended': true,
  'access_revision': 3,
  'history': [
    {'suspended': true, 'changed_by': 'owner@example.com', 'changed_at': '2026-12-13T11:45:00Z'}
  ],
};

http.Response directory() => http.Response(jsonEncode({'items': [owner, staff]}), 200);

void main() {
  test('requires a current staff confirmation and ignores repeated clicks', () async {
    final pending = Completer<http.Response>();
    var writes = 0;
    final repo = ResearchRepository(client: MockClient((request) async {
      if (request.method == 'GET') return directory();
      writes++;
      return pending.future;
    }));
    final bloc = AdminBloc(repo);
    final ready = bloc.stream.firstWhere((s) => s.accounts.isNotEmpty);
    bloc.add(const AdminListRequested());
    final loaded = await ready;
    final manager = loaded.accounts.first;
    final account = loaded.accounts.last;
    bloc
      ..add(AccessPrompted(manager))
      ..add(AccessConfirmed(manager))
      ..add(AccessConfirmed(account))
      ..add(AccessPrompted(account))
      ..add(const AdminListRequested());
    await Future<void>.delayed(Duration.zero);
    bloc.add(AccessConfirmed(account));
    await Future<void>.delayed(Duration.zero);
    expect(writes, 0);
    final current = bloc.state.accounts.last;
    final failed = bloc.stream.firstWhere((s) => s.error != null);
    bloc
      ..add(AccessPrompted(current))
      ..add(AccessConfirmed(current))
      ..add(AccessConfirmed(current));
    await Future<void>.delayed(Duration.zero);
    pending.complete(http.Response('{}', 409));
    final result = await failed;
    expect(writes, 1);
    expect(result.error, contains('Refresh'));
    expect(result.accounts.last.suspended, isFalse);
    expect(result.confirming, isNull);
    await bloc.close();
    repo.close();
  });

  for (final width in [900.0, 1440.0]) {
    testWidgets('confirm, cancel, restore and view history at $width', (tester) async {
      tester.view.physicalSize = Size(width, 950);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final changes = <Object>[];
      final repo = ResearchRepository(client: MockClient((request) async {
        if (request.method == 'GET') return directory();
        expect(request.url.path, '/api/market-research/admin/accounts/access');
        changes.add(jsonDecode(request.body));
        return http.Response(jsonEncode(changes.length == 1 ? paused : {...staff, 'access_revision': 4}), 200);
      }));
      addTearDown(repo.close);
      await tester.pumpWidget(RepositoryProvider.value(
        value: repo,
        child: MaterialApp(
          theme: buildIthuteTheme(),
          home: const Scaffold(body: SingleChildScrollView(child: AdministratorsPage())),
        ),
      ));
      await tester.pumpAndSettle();
      Future<void> tap(String label) async {
        await tester.tap(find.text(label));
        await tester.pumpAndSettle();
      }

      expect(find.text('Suspend'), findsOneWidget);
      await tap('Suspend');
      await tap('Cancel');
      expect(changes, isEmpty);
      await tap('Suspend');
      await tap('Suspend access');
      expect(find.text('Suspended'), findsOneWidget);
      expect(changes.single, {'email': 'staff@example.com', 'action': 'suspend', 'revision': 2});
      tester.view.physicalSize = const Size(320, 920);
      await tester.pumpAndSettle();
      expect(find.text('Reactivate'), findsNothing);
      expect(find.text('Suspend'), findsNothing);
      await tester.tap(find.byTooltip('Show access history'));
      await tester.pumpAndSettle();
      expect(find.text('Suspended by owner@example.com'), findsOneWidget);
      tester.view.physicalSize = Size(width, 950);
      await tester.pumpAndSettle();
      await tap('Reactivate');
      await tap('Reactivate access');
      expect(changes.last, {'email': 'staff@example.com', 'action': 'reactivate', 'revision': 3});
      expect(find.text('Active'), findsNWidgets(2));
      expect(tester.takeException(), isNull);
    }, variant: TargetPlatformVariant.only(TargetPlatform.linux));
  }
}
