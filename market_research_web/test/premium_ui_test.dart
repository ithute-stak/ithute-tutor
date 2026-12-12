import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:ithute_market_research/core/theme/ithute_theme.dart';
import 'package:ithute_market_research/features/dashboard/overview.dart';
import 'package:ithute_market_research/registration.dart';
import 'package:ithute_market_research/research_bloc.dart';
import 'package:ithute_market_research/shared/widgets/metric_card.dart';

void main() {
  for (final width in [320.0, 390.0, 768.0, 1440.0]) {
    testWidgets('overview shows real metrics at ${width.toInt()}px', (
      tester,
    ) async {
      tester.view.physicalSize = Size(width, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      await tester.pumpWidget(
        MaterialApp(
          theme: buildIthuteTheme(),
          home: Scaffold(
            body: SingleChildScrollView(
              padding: const EdgeInsets.all(14),
              child: DashboardOverview(
                data: {
                  'total': 5,
                  'contact_opt_ins': 2,
                  'ready_campus': {'Hlotse': 3},
                  'district': {'Leribe': 3, 'Maseru': 2},
                  'courses': {'Web development': 4, 'AI': 2},
                  'trends': {
                    'daily': {'2026-12-01': 2, '2026-12-02': 3},
                    'weekly': {'2026-11-30': 5},
                  },
                },
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.byType(MetricCard), findsNWidgets(4));
      expect(find.text('Total responses'), findsOneWidget);
      expect(find.text('Districts reached'), findsOneWidget);
      await tester.ensureVisible(find.text('Weekly'));
      await tester.tap(find.text('Weekly'));
      await tester.pumpAndSettle();
      expect(find.text('2026-11-30'), findsOneWidget);
      expect(find.text('2026-12-01'), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets(
      'registration journey and retry preserve request at ${width.toInt()}px',
      (tester) async {
        tester.view.physicalSize = Size(width, 900);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        final keys = <String?>[];
        final bodies = <String>[];
        final repo = ResearchRepository(
          client: MockClient((request) async {
            if (request.method == 'GET') {
              return http.Response(
                '{"items":[{"id":"intake-1","label":"January intake","course":"Web development","tuition_maloti":500}]}',
                200,
              );
            }
            keys.add(
              request.headers['Idempotency-Key'] ??
                  request.headers['idempotency-key'],
            );
            bodies.add(request.body);
            return keys.length == 1
                ? http.Response('{}', 503)
                : http.Response('{"reference":"ITH-TEST-001"}', 201);
          }),
        );
        await tester.pumpWidget(
          RepositoryProvider<ResearchRepository>(
            create: (_) => repo,
            dispose: (repo) => repo.close(),
            child: MaterialApp(
              theme: buildIthuteTheme(),
              home: const RegistrationPage(),
            ),
          ),
        );
        await tester.pumpAndSettle();
        await tester.ensureVisible(find.text('January intake'));
        await tester.tap(find.text('January intake'));
        await tester.pumpAndSettle();
        final fields = find.byType(TextFormField);
        expect(fields, findsNWidgets(3));
        for (final entry in [
          'Test',
          'Student',
          '+26650000000',
        ].asMap().entries) {
          await tester.ensureVisible(fields.at(entry.key));
          await tester.enterText(fields.at(entry.key), entry.value);
          await tester.pumpAndSettle();
        }
        final checkboxes = find.byType(CheckboxListTile);
        for (var i = 0; i < 2; i++) {
          await tester.ensureVisible(checkboxes.at(i));
          await tester.tap(checkboxes.at(i));
          await tester.pumpAndSettle();
        }
        final submit = find.text('Submit application');
        await tester.ensureVisible(submit);
        await tester.tap(submit);
        await tester.pumpAndSettle();
        expect(keys, hasLength(1));
        await tester.ensureVisible(submit);
        await tester.tap(submit);
        await tester.pumpAndSettle();
        expect(keys, hasLength(2));
        expect(keys.first, isNotNull);
        expect(keys.first, keys.last);
        expect(bodies.first, bodies.last);
        expect(jsonDecode(bodies.first)['intake_id'], 'intake-1');
        expect(find.text('ITH-TEST-001'), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );
  }
}
