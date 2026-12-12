import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:url_launcher/url_launcher.dart';
import '../../core/theme/ithute_theme.dart';
import '../../core/layout/admin_sidebar.dart';
import '../../research_bloc.dart';
import '../../contact_panel.dart';
import '../../campus_ranking.dart';
import '../../site_assessment.dart';
import '../../district_heatmap.dart';
import '../../course_settings.dart';
import '../../intake_settings.dart';
import 'overview.dart';
import '../applications/applications_page.dart';
import '../../shared/widgets/ranking_card.dart';
import '../../shared/widgets/panel.dart';

class Dashboard extends StatefulWidget {
  const Dashboard({super.key});
  @override
  State<Dashboard> createState() => _DashboardState();
}

class _DashboardState extends State<Dashboard> {
  int selected = 0;
  Future<void> chooseDates() async {
    final now = DateTime.now();
    final range = await showDateRangePicker(
      context: context,
      firstDate: DateTime(2020),
      lastDate: DateTime(now.year, now.month, now.day),
    );
    if (!mounted || range == null) return;
    final cubit = context.read<DashboardCubit>();
    String day(DateTime d) => d.toIso8601String().substring(0, 10);
    await cubit.refresh(
      scope: {
        ...cubit.filters,
        'start': day(range.start),
        'end': day(range.end),
      },
    );
  }

  Widget filters(BuildContext context, DashboardState state) {
    final cubit = context.read<DashboardCubit>();
    final scope = cubit.filters;
    return Wrap(
      spacing: 8,
      runSpacing: 8,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        OutlinedButton.icon(
          onPressed: state.loading ? null : chooseDates,
          icon: const Icon(Icons.date_range),
          label: Text(
            scope['start'] == null
                ? 'All dates'
                : "${scope['start']} – ${scope['end']}",
            textAlign: TextAlign.center,
          ),
        ),
        SizedBox(
          width: 220,
          child: DropdownButtonFormField<String>(
            key: ValueKey(scope['district']),
            initialValue: scope['district'] ?? '',
            isExpanded: true,
            decoration: const InputDecoration(labelText: 'Research district'),
            items: [
              const DropdownMenuItem(value: '', child: Text('All districts')),
              for (final d in ContactDirectory.districts)
                DropdownMenuItem(value: d, child: Text(d)),
            ],
            onChanged: state.loading
                ? null
                : (v) {
                    final next = {...scope};
                    if (v == null || v.isEmpty) {
                      next.remove('district');
                    } else {
                      next['district'] = v;
                    }
                    cubit.refresh(scope: next);
                  },
          ),
        ),
        if (scope.isNotEmpty)
          TextButton(
            onPressed: state.loading ? null : () => cubit.refresh(scope: {}),
            child: const Text('Clear filters'),
          ),
      ],
    );
  }

  final scroll = ScrollController();
  static const sections = [
    ('Overview', Icons.dashboard_outlined, 'Key research indicators'),
    (
      'Student Applications',
      Icons.assignment_ind_outlined,
      'Review applicants and manage places by course intake',
    ),
    (
      'Course Intakes',
      Icons.calendar_month_outlined,
      'Manage formal registration periods and tuition',
    ),
    (
      'District analysis',
      Icons.map_outlined,
      'Geographical demand across Lesotho',
    ),
    ('Courses', Icons.school_outlined, 'Learning interests and access'),
    (
      'Student interest',
      Icons.groups_outlined,
      'Readiness, affordability and schedules',
    ),
    (
      'Campus planning',
      Icons.location_city_outlined,
      'Campus ranking and site feasibility',
    ),
    ('Contacts', Icons.contacts_outlined, 'Consenting prospective students'),
    ('Reports', Icons.description_outlined, 'Download research reports'),
    (
      'Survey Settings',
      Icons.settings_outlined,
      'Manage course selections and learning topics',
    ),
  ];
  @override
  void dispose() {
    scroll.dispose();
    super.dispose();
  }

  void select(int value) {
    if (scroll.hasClients) scroll.jumpTo(0);
    setState(() => selected = value);
  }

  Widget rankings(Map<String, dynamic> data, List<(String, String)> items) =>
      LayoutBuilder(
        builder: (context, c) {
          final w = c.maxWidth >= 700 ? (c.maxWidth - 12) / 2 : c.maxWidth;
          return Wrap(
            spacing: 12,
            runSpacing: 12,
            children: [
              for (final item in items)
                SizedBox(
                  width: w,
                  child: RankingCard(
                    title: item.$2,
                    values: Map<String, dynamic>.from(
                      data[item.$1] as Map? ?? {},
                    ),
                  ),
                ),
            ],
          );
        },
      );

  Widget section(BuildContext context, Map<String, dynamic> data) {
    switch (selected) {
      case 0:
        return DashboardOverview(data: data);
      case 1:
        return ApplicationsPage(openIntakes: () => select(2));
      case 2:
        return const IntakeSettings();
      case 3:
        return Column(
          children: [
            DistrictHeatmap(
              counts: Map<String, dynamic>.from(data['district'] as Map? ?? {}),
            ),
            const SizedBox(height: 16),
            rankings(data, [('district', 'District demand')]),
          ],
        );
      case 4:
        return rankings(data, [
          ('courses', 'Popular courses'),
          ('mode', 'Learning preference'),
          ('device', 'Device access'),
          ('internet', 'Internet access'),
        ]);
      case 5:
        return rankings(data, [
          ('readiness', 'Enrolment readiness'),
          ('budget', 'Monthly tuition'),
          ('schedule', 'Schedule'),
        ]);
      case 6:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            rankings(data, [
              ('ready_campus', 'Ready to attend campus'),
              ('campus', 'Preferred physical campuses'),
            ]),
            const CampusRanking(),
            const SiteAssessmentPanel(),
          ],
        );
      case 7:
        return const ContactDirectory();
      case 9:
        return const CourseSettings();
      default:
        return Wrap(
          spacing: 12,
          runSpacing: 8,
          children: [
            for (final kind in ['pdf', 'xlsx'])
              OutlinedButton.icon(
                icon: const Icon(Icons.download),
                label: Text('Download ${kind.toUpperCase()}'),
                onPressed: () async {
                  try {
                    if (await launchUrl(
                      Uri.base.resolve(
                        '/api/market-research/reports/$kind${context.read<DashboardCubit>().filterQuery}',
                      ),
                      webOnlyWindowName: '_blank',
                    ))
                      return;
                  } catch (_) {}
                  if (context.mounted)
                    ScaffoldMessenger.of(context).showSnackBar(
                      const SnackBar(
                        content: Text('Could not open report download.'),
                      ),
                    );
                },
              ),
          ],
        );
    }
  }

  @override
  Widget build(
    BuildContext context,
  ) => BlocBuilder<DashboardCubit, DashboardState>(
    builder: (context, state) => LayoutBuilder(
      builder: (context, c) {
        final wide = c.maxWidth >= 900;
        final content = Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (!wide)
              Padding(
                padding: const EdgeInsets.fromLTRB(14, 12, 14, 0),
                child: DropdownButtonFormField<int>(
                  key: ValueKey(selected),
                  initialValue: selected,
                  isExpanded: true,
                  decoration: const InputDecoration(
                    labelText: 'Dashboard section',
                  ),
                  items: [
                    for (var i = 0; i < sections.length; i++)
                      DropdownMenuItem(value: i, child: Text(sections[i].$1)),
                  ],
                  onChanged: (value) {
                    if (value != null) select(value);
                  },
                ),
              ),
            Expanded(
              child: SingleChildScrollView(
                controller: scroll,
                padding: EdgeInsets.all(wide ? 28 : 14),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text(
                      sections[selected].$1,
                      style: const TextStyle(
                        fontSize: 30,
                        fontWeight: FontWeight.w800,
                        color: ink,
                      ),
                    ),
                    const SizedBox(height: 6),
                    Text(
                      sections[selected].$3,
                      style: const TextStyle(color: muted),
                    ),
                    if (!wide ||
                        defaultTargetPlatform == TargetPlatform.android ||
                        defaultTargetPlatform == TargetPlatform.iOS)
                      const Padding(
                        padding: EdgeInsets.only(top: 8),
                        child: Text(
                          'Read-only dashboard. Use a computer to make changes.',
                        ),
                      ),
                    const SizedBox(height: 16),
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: [
                        if (selected != 1)
                          OutlinedButton.icon(
                            onPressed: state.loading
                                ? null
                                : () => context.read<DashboardCubit>().refresh(),
                            icon: const Icon(Icons.refresh),
                            label: const Text('Refresh'),
                          ),
                        TextButton.icon(
                          onPressed: () => launchUrl(
                            Uri.base.resolve('/research/admin.html'),
                            webOnlyWindowName: '_self',
                          ),
                          icon: const Icon(Icons.manage_accounts_outlined),
                          label: const Text('Account / sign out'),
                        ),
                      ],
                    ),
                    const SizedBox(height: 12),
                    if (selected == 0 || (selected >= 3 && selected <= 6) || selected == 8) ...[
                      IthutePanel(
                        padding: const EdgeInsets.all(12),
                        child: filters(context, state),
                      ),
                      const SizedBox(height: 16),
                    ],
                    if (selected == 6)
                      const Text(
                        'Demand charts use selected filters; site assessments and campus recommendations use all-time data.',
                      ),
                    if (state.loading) const LinearProgressIndicator(),
                    if (state.error != null)
                      IthutePanel(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              state.error!,
                              style: TextStyle(
                                color: Theme.of(context).colorScheme.error,
                              ),
                            ),
                            const SizedBox(height: 12),
                            OutlinedButton.icon(
                              onPressed: () =>
                                  context.read<DashboardCubit>().refresh(),
                              icon: const Icon(Icons.refresh),
                              label: const Text('Try again'),
                            ),
                          ],
                        ),
                      ),
                    if (state.summary != null) section(context, state.summary!),
                  ],
                ),
              ),
            ),
          ],
        );
        if (!wide) return content;
        return Row(
          children: [
            AdminSidebar(
              sections: sections,
              selected: selected,
              onSelected: select,
            ),
            const VerticalDivider(width: 1),
            Expanded(child: content),
          ],
        );
      },
    ),
  );
}
