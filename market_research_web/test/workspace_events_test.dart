import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:ithute_market_research/features/applications/application_data.dart';
import 'package:ithute_market_research/features/applications/review_bloc.dart';
import 'package:ithute_market_research/features/dashboard/dashboard_bloc.dart';
import 'package:ithute_market_research/features/settings/settings_bloc.dart';
import 'package:ithute_market_research/main.dart';
import 'package:ithute_market_research/research_bloc.dart';
import 'package:ithute_market_research/welcome.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  test('leaving the dashboard invalidates an outstanding summary', () async {
    final reply = Completer<http.Response>();
    final started = Completer<void>();
    final repo = ResearchRepository(client: MockClient((request) async {
      started.complete();
      return reply.future;
    }));
    final bloc = DashboardBloc(repo);
    bloc.add(const DashboardOpened());
    await started.future;
    final left = bloc.stream.firstWhere((s) => !s.admin);
    bloc.add(const SurveyOpened());
    await left;
    reply.complete(http.Response('{"total":12}', 200));
    await Future<void>.delayed(Duration.zero);
    expect(bloc.state.admin, isFalse);
    expect(bloc.state.summary, isNull);
    await bloc.close();
    repo.close();
  });

  test('an intake save is applied once and reloaded with its course options', () async {
    final pending = Completer<http.Response>();
    final writes = <String>[];
    final repo = ResearchRepository(client: MockClient((request) async {
      if (request.method == 'PUT') {
        writes.add(request.url.path);
        return pending.future;
      }
      return http.Response('{"items":[{"label":"Updated"}]}', 200);
    }));
    final bloc = SettingsBloc(repo, Catalog.intakes);
    final done = bloc.stream.firstWhere((s) => !s.busy);
    const save = SettingsSaved({'label': 'Updated'}, id: 'intake-1');
    bloc
      ..add(save)
      ..add(save)
      ..add(const SettingsRequested());
    await Future<void>.delayed(Duration.zero);
    pending.complete(http.Response('{}', 200));
    final state = await done;
    expect(writes, ['/api/market-research/registration/admin/intakes/intake-1']);
    expect(state.items.single['label'], 'Updated');
    expect(state.courses, hasLength(1));
    await bloc.close();
    repo.close();
  });

  test('duplicate confirmations are ignored and the previous revision is preserved', () async {
    final posted = <Json>[];
    final repo = ResearchRepository(client: MockClient((request) async {
      if (request.method == 'POST') {
        posted.add(jsonDecode(request.body) as Json);
        return http.Response('{}', 200);
      }
      return http.Response(
          jsonEncode({
            'id': 'test-1',
            'first_name': 'Test',
            'last_name': 'Applicant',
            'phone': '50000000',
            'status': 'submitted',
            'revision': 3,
            'consent_version': 'v1',
            'actions': ['accepted'],
            'history': [],
            'created_at': '2026-12-12T10:00:00Z',
            'intake': 'January',
            'course': 'Programming',
            'capacity': 2,
            'accepted': 1,
          }),
          200);
    }));
    final bloc = ReviewBloc(ApplicationApi(repo), 'test-1');
    final loaded = bloc.stream.firstWhere((s) => s.item != null);
    bloc.add(const ReviewRequested());
    await loaded;
    const confirm = DecisionConfirmed(ApplicationStatus.accepted, 'Checked');
    final result = bloc.stream.firstWhere((s) => s.saved);
    bloc
      ..add(const DecisionSelected(ApplicationStatus.accepted))
      ..add(confirm)
      ..add(confirm);
    await result;
    expect(posted, [
      {'status': 'accepted', 'revision': 3, 'note': 'Checked'}
    ]);
    await bloc.close();
    repo.close();
  });

  testWidgets('rail, resizing and refresh preserve filters and target the current section',
      (tester) async {
    tester.view.physicalSize = const Size(1440, 1000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    SharedPreferences.setMockInitialValues({FirstVisit.preferenceKey: true});
    final calls = <Uri>[];
    final repo = ResearchRepository(client: MockClient((request) async {
      calls.add(request.url);
      expect(request.method, 'GET');
      if (request.url.path.endsWith('/options')) {
        return http.Response('{"districts":[],"campuses":[],"courses":[]}', 200);
      }
      return http.Response(
          '{"items":[],"counts":{},"intakes":[],"offset":0,"total":0,"ranking":[],"shortlist":[],"districts":{}}',
          200);
    }));
    await tester.pumpWidget(TutorApp(repository: repo));
    await tester.pumpAndSettle();
    Future<void> tap(Finder target) async {
      await tester.ensureVisible(target);
      await tester.tap(target);
      await tester.pumpAndSettle();
    }

    await tap(find.text('Admin'));
    await tap(find.byTooltip('Collapse sidebar'));
    await tap(find.byTooltip('Student Applications'));
    await tester.enterText(find.byType(TextField).first, 'Mpho');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    final before = calls.length;
    await tap(find.byTooltip('Expand sidebar'));
    tester.view.physicalSize = const Size(390, 900);
    await tester.pumpAndSettle();
    expect(find.text('Mpho'), findsOneWidget);
    expect(calls.length, before);
    await tap(find.byTooltip('Refresh'));
    expect(calls.last.queryParameters['q'], 'Mpho');
    tester.view.physicalSize = const Size(1440, 1000);
    await tester.pumpAndSettle();
    for (final tab in ['intakes', 'contacts', 'settings', 'campus', 'reports']) {
      await tap(find.byKey(ValueKey('nav-$tab')));
      calls.clear();
      await tap(find.text('Refresh'));
      final expected = switch (tab) {
        'intakes' => ['intakes', 'course-catalog'],
        'settings' => ['course-catalog'],
        'contacts' => ['contacts'],
        'campus' => ['summary', 'recommendations', 'sites'],
        _ => ['summary']
      };
      expect(calls.map((u) => u.pathSegments.last), unorderedEquals(expected), reason: tab);
      expect(tester.takeException(), isNull);
    }
  });
}
