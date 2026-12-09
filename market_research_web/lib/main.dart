import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'research_bloc.dart';
import 'welcome.dart';
import 'course_detail.dart';
import 'course_settings.dart';
import 'intake_settings.dart';
import 'registration.dart';
import 'contact_panel.dart';
import 'campus_ranking.dart';
import 'site_assessment.dart';
import 'district_heatmap.dart';
import 'package:url_launcher/url_launcher.dart';

const ink = Color(0xff102c35);
const teal = Color(0xff087f75);
const muted = Color(0xff53676b);
const canvas = Color(0xfff4f8f7);

void main() => runApp(const TutorApp());

class TutorApp extends StatelessWidget {
  const TutorApp({super.key, this.autoLoad = true, this.repository});
  final bool autoLoad;
  final ResearchRepository? repository;
  @override
  Widget build(BuildContext context) => RepositoryProvider<ResearchRepository>(
    create: (_) => repository ?? ResearchRepository(),
    dispose: (repo) => repo.close(),
    child: MultiBlocProvider(
      providers: [
        BlocProvider(
          create: (context) {
            final bloc = ResearchBloc(context.read<ResearchRepository>());
            if (autoLoad) bloc.add(const SurveyStarted());
            return bloc;
          },
        ),
        BlocProvider(
          create: (context) =>
              DashboardCubit(context.read<ResearchRepository>()),
        ),
      ],
      child: MaterialApp(
        debugShowCheckedModeBanner: false,
        title: 'Ithute School',
        theme: ThemeData(
          useMaterial3: true,
          colorScheme: ColorScheme.fromSeed(
            seedColor: teal,
            surface: Colors.white,
          ),
          scaffoldBackgroundColor: canvas,
          appBarTheme: const AppBarTheme(
            backgroundColor: ink,
            foregroundColor: Colors.white,
            surfaceTintColor: Colors.transparent,
            elevation: 0,
            scrolledUnderElevation: 0,
            iconTheme: IconThemeData(color: Colors.white),
            actionsIconTheme: IconThemeData(color: Colors.white),
            titleTextStyle: TextStyle(color: Colors.white, fontSize: 20, fontWeight: FontWeight.w800),
          ),
          inputDecorationTheme: InputDecorationTheme(
            filled: true,
            fillColor: const Color(0xfff8fbfa),
            contentPadding: const EdgeInsets.symmetric(horizontal: 18, vertical: 19),
            labelStyle: const TextStyle(color: muted, fontWeight: FontWeight.w500),
            floatingLabelStyle: const TextStyle(color: teal, fontWeight: FontWeight.w700),
            hintStyle: const TextStyle(color: Color(0xff64777a)),
            prefixIconColor: teal,
            suffixIconColor: muted,
            border: OutlineInputBorder(borderRadius: BorderRadius.circular(14)),
            enabledBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(14),
              borderSide: const BorderSide(color: Color(0xffcbdad6)),
            ),
            focusedBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(14),
              borderSide: const BorderSide(color: teal, width: 2),
            ),
            errorBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(14),
              borderSide: const BorderSide(color: Color(0xffb42318)),
            ),
            focusedErrorBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(14),
              borderSide: const BorderSide(color: Color(0xffb42318), width: 2),
            ),
            disabledBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(14),
              borderSide: const BorderSide(color: Color(0xffe1e9e6)),
            ),
          ),
          filledButtonTheme: FilledButtonThemeData(
            style: FilledButton.styleFrom(
              minimumSize: const Size(0, 52),
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
              textStyle: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15),
            ),
          ),
          outlinedButtonTheme: OutlinedButtonThemeData(
            style: OutlinedButton.styleFrom(
              minimumSize: const Size(0, 52),
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
              side: const BorderSide(color: Color(0xffcbdad6)),
            ),
          ),
        ),
        home: Uri.base.queryParameters['view'] == 'registration'
            ? const RegistrationPage()
            : Uri.base.queryParameters['view'] == 'admin'
            ? const ResearchPage()
            : const FirstVisit(child: ResearchPage()),
      ),
    ),
  );
}

class ResearchPage extends StatefulWidget {
  const ResearchPage({super.key});
  @override
  State<ResearchPage> createState() => _ResearchPageState();
}

class _ResearchPageState extends State<ResearchPage> {
  bool admin = Uri.base.queryParameters['view'] == 'admin';
  final surveyScroll = ScrollController();
  @override
  void dispose() {
    surveyScroll.dispose();
    super.dispose();
  }
  @override
  void initState() {
    super.initState();
    if (admin) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) context.read<DashboardCubit>().refresh();
      });
    }
  }
  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      titleSpacing: 16,
      flexibleSpace: const DecoratedBox(decoration: BoxDecoration(gradient: LinearGradient(colors: [ink, Color(0xff12665e)]))),
      title: const Row(
        children: [
          Icon(Icons.school_rounded, color: Color(0xffb9f4e1)),
          SizedBox(width: 10),
          Flexible(
            child: Text(
              'Ithute School',
              overflow: TextOverflow.ellipsis,
              style: TextStyle(fontWeight: FontWeight.w800, color: Colors.white),
            ),
          ),
        ],
      ),
      actions: [
        if (!admin) TextButton(
          onPressed: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const RegistrationPage())),
          child: const Text('Apply', style: TextStyle(color: Colors.white)),
        ),
        TextButton.icon(
          style: TextButton.styleFrom(foregroundColor: Colors.white, backgroundColor: Colors.white12),
          onPressed: () {
            setState(() => admin = !admin);
            if (admin) context.read<DashboardCubit>().refresh();
          },
          icon: Icon(admin ? Icons.arrow_back : Icons.lock_outline, size: 18),
          label: Text(admin ? 'Survey' : 'Admin'),
        ),
        const SizedBox(width: 8),
      ],
    ),
    body: admin ? const SafeArea(child: Dashboard()) : BlocListener<ResearchBloc, ResearchState>(
      listenWhen: (previous, current) => previous.step != current.step ||
          (previous.status != current.status && current.status == ResearchStatus.success),
      listener: (context, state) {
        if (surveyScroll.hasClients) surveyScroll.jumpTo(0);
      },
      child: SafeArea(
      child: LayoutBuilder(
        builder: (context, constraints) {
          final wide = constraints.maxWidth >= 1000;
          final motion = MediaQuery.disableAnimationsOf(context)
              ? Duration.zero
              : const Duration(milliseconds: 300);
          return SingleChildScrollView(
            controller: surveyScroll,
            padding: EdgeInsets.symmetric(
              horizontal: constraints.maxWidth < 480 ? 14 : 28,
              vertical: 24,
            ),
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 1240),
                child: AnimatedSwitcher(
                  duration: motion,
                  child: admin
                      ? const Dashboard(key: ValueKey('admin'))
                      : BlocBuilder<ResearchBloc, ResearchState>(
                          key: const ValueKey('survey'),
                          builder: (context, state) {
                            final form = SurveyPanel(state: state);
                            if (state.step != 0 || state.status == ResearchStatus.success) {
                              return Center(child: ConstrainedBox(
                                constraints: const BoxConstraints(maxWidth: 760),
                                child: form,
                              ));
                            }
                            return wide
                                ? Row(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      const Expanded(
                                        flex: 4,
                                        child: HeroPanel(),
                                      ),
                                      const SizedBox(width: 28),
                                      Expanded(flex: 6, child: form),
                                    ],
                                  )
                                : Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.stretch,
                                    children: [
                                      const HeroPanel(),
                                      const SizedBox(height: 20),
                                      form,
                                    ],
                                  );
                          },
                        ),
                ),
              ),
            ),
          );
        },
      ),
    ),
    ),
  );
}

class HeroPanel extends StatelessWidget {
  const HeroPanel({super.key});
  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, c) {
      final compact = c.maxWidth < 500;
      return Container(
        clipBehavior: Clip.antiAlias,
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(28),
          gradient: const LinearGradient(
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
            colors: [Color(0xff102c35), Color(0xff12665e)],
          ),
        ),
        child: Stack(
          children: [
            Positioned(
              top: -78,
              right: -75,
              child: Container(
                width: 230,
                height: 230,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  border: Border.all(color: Colors.white12, width: 35),
                ),
              ),
            ),
            Positioned(
              bottom: -70,
              left: -40,
              child: Container(
                width: 180,
                height: 180,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  border: Border.all(color: Colors.white12, width: 25),
                ),
              ),
            ),
            Padding(
              padding: EdgeInsets.all(compact ? 24 : 36),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 12,
                      vertical: 8,
                    ),
                    decoration: BoxDecoration(
                      color: Colors.white12,
                      borderRadius: BorderRadius.circular(30),
                    ),
                    child: const Text(
                      '✦  LEARN. BUILD. GROW.',
                      style: TextStyle(
                        color: Color(0xffa9f2dc),
                        fontSize: 12,
                        fontWeight: FontWeight.w700,
                        letterSpacing: 1,
                      ),
                    ),
                  ),
                  const SizedBox(height: 22),
                  Text(
                    'Shape your future with Ithute.',
                    style: TextStyle(
                      color: Colors.white,
                      fontSize: compact ? 34 : 48,
                      height: 1.08,
                      fontWeight: FontWeight.w800,
                      letterSpacing: -1.4,
                    ),
                  ),
                  const SizedBox(height: 18),
                  const Text(
                    'A new way to learn technology in Lesotho. Help us decide where our first physical campus should open and what we should teach.',
                    style: TextStyle(
                      color: Color(0xffdbefeb),
                      height: 1.5,
                      fontSize: 16,
                    ),
                  ),
                  const SizedBox(height: 24),
                  const Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      HeroTag(Icons.public, '10 districts'),
                      HeroTag(Icons.laptop_mac, 'Online + campus'),
                      HeroTag(Icons.schedule, '3 minute survey'),
                    ],
                  ),
                  if (!compact) ...[
                    const SizedBox(height: 28),
                    const Divider(color: Colors.white24),
                    const SizedBox(height: 12),
                    const Text(
                      'Your voice shapes the next generation of technology education.',
                      style: TextStyle(color: Colors.white70, height: 1.5),
                    ),
                  ],
                ],
              ),
            ),
          ],
        ),
      );
    },
  );
}

class HeroTag extends StatelessWidget {
  const HeroTag(this.icon, this.label, {super.key});
  final IconData icon;
  final String label;
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
    decoration: BoxDecoration(
      border: Border.all(color: Colors.white24),
      borderRadius: BorderRadius.circular(12),
    ),
    child: Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Icon(icon, color: Colors.white70, size: 16),
        const SizedBox(width: 6),
        Text(label, style: const TextStyle(color: Colors.white, fontSize: 12)),
      ],
    ),
  );
}

class SurveyPanel extends StatelessWidget {
  const SurveyPanel({super.key, required this.state});
  final ResearchState state;
  Map<String, String> catalog(String key) => {
    for (final item in (state.options[key] as List? ?? []))
      item.toString(): item.toString(),
  };
  Widget dropdown(
    BuildContext context,
    String key,
    String label,
    Map<String, String> options,
  ) => DropdownButtonFormField<String>(
    key: ValueKey(key),
    initialValue: options.containsKey(state.answers[key])
        ? state.answers[key]
        : null,
    isExpanded: true,
    icon: const Icon(Icons.keyboard_arrow_down_rounded, color: teal),
    dropdownColor: Colors.white,
    borderRadius: BorderRadius.circular(14),
    menuMaxHeight: 360,
    decoration: InputDecoration(
      labelText: label,
      prefixIcon: Icon(switch (key) {
        'district' => Icons.map_outlined,
        'campus' => Icons.location_on_outlined,
        'budget' => Icons.account_balance_wallet_outlined,
        'schedule' => Icons.calendar_today_outlined,
        'device' => Icons.devices_outlined,
        'internet' => Icons.wifi,
        'readiness' => Icons.event_available_outlined,
        _ => Icons.list_alt_outlined,
      }, size: 21),
    ),
    items: options.entries
        .map(
          (e) => DropdownMenuItem(
            value: e.key,
            child: Text(e.value, overflow: TextOverflow.ellipsis),
          ),
        )
        .toList(),
    onChanged: state.busy
        ? null
        : (v) {
            if (v != null)
              context.read<ResearchBloc>().add(AnswerChanged(key, v));
          },
  );
  Widget pair(BuildContext context, Widget a, Widget b) => LayoutBuilder(
    builder: (context, c) => c.maxWidth >= 560
        ? Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(child: a),
              const SizedBox(width: 12),
              Expanded(child: b),
            ],
          )
        : Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [a, const SizedBox(height: 12), b],
          ),
  );
  Widget choice(
    BuildContext context,
    String key,
    String label,
    Map<String, String> values,
  ) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(
        label,
        style: const TextStyle(fontWeight: FontWeight.w700, color: ink),
      ),
      const SizedBox(height: 8),
      Wrap(
        spacing: 8,
        runSpacing: 8,
        children: [
          for (final e in values.entries)
            ChoiceChip(
              label: Text(e.value),
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
              side: BorderSide(color: state.answers[key] == e.key ? teal : const Color(0xffcbdad6)),
              selectedColor: const Color(0xffd9f1eb),
              backgroundColor: const Color(0xfff8fbfa),
              labelStyle: TextStyle(color: state.answers[key] == e.key ? teal : ink, fontWeight: FontWeight.w600),
              selected: state.answers[key] == e.key,
              onSelected: state.busy
                  ? null
                  : (_) => context.read<ResearchBloc>().add(
                      AnswerChanged(key, e.key),
                    ),
            ),
        ],
      ),
    ],
  );
  @override
  Widget build(BuildContext context) {
    final bloc = context.read<ResearchBloc>();
    final duration = MediaQuery.disableAnimationsOf(context)
        ? Duration.zero
        : const Duration(milliseconds: 260);
    final compact = MediaQuery.sizeOf(context).width < 480;
    return Container(
      padding: EdgeInsets.all(compact ? 18 : 28),
      decoration: BoxDecoration(
        color: Colors.white,
        border: Border.all(color: const Color(0xffdce7e4)),
        borderRadius: BorderRadius.circular(24),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (state.status == ResearchStatus.success) ...[
            const Icon(Icons.check_circle_rounded, color: teal, size: 64),
            const SizedBox(height: 18),
            const Text(
              'Thank you for shaping Ithute!',
              textAlign: TextAlign.center,
              style: TextStyle(
                fontSize: 26,
                fontWeight: FontWeight.w800,
                color: ink,
              ),
            ),
            const SizedBox(height: 12),
            const Text(
              'Your response has been received. This is an expression of interest, not an admission or payment request.',
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: 12),
            SelectableText(state.reference ?? '', textAlign: TextAlign.center),
            if (state.reference != null) ContactPanel(reference: state.reference!),
            const SizedBox(height: 20),
            OutlinedButton(
              onPressed: () => bloc.add(const SurveyReset()),
              child: const Text('Back to survey'),
            ),
          ] else if (state.options.isEmpty) ...[
            const Text(
              'Register your interest',
              style: TextStyle(
                fontSize: 27,
                fontWeight: FontWeight.w800,
                color: ink,
              ),
            ),
            const SizedBox(height: 20),
            if (state.error != null) ...[
              Text(state.error!),
              const SizedBox(height: 12),
              FilledButton(
                onPressed: () => bloc.add(const SurveyStarted()),
                child: const Text('Try again'),
              ),
            ] else
              const LinearProgressIndicator(),
          ] else ...[
            Text(
              'STEP ${state.step + 1} OF 3',
              style: const TextStyle(
                color: teal,
                fontWeight: FontWeight.w800,
                fontSize: 12,
                letterSpacing: 1.2,
              ),
            ),
            const SizedBox(height: 8),
            const Text(
              'Register your interest',
              style: TextStyle(
                fontSize: 27,
                fontWeight: FontWeight.w800,
                color: ink,
              ),
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                for (var i = 0; i < 3; i++)
                  Expanded(
                    child: Padding(
                      padding: EdgeInsets.only(right: i == 2 ? 0 : 6),
                      child: AnimatedContainer(
                        duration: duration,
                        height: 5,
                        decoration: BoxDecoration(
                          color: i <= state.step
                              ? teal
                              : const Color(0xffe2ebe9),
                          borderRadius: BorderRadius.circular(5),
                        ),
                      ),
                    ),
                  ),
              ],
            ),
            const SizedBox(height: 22),
            AnimatedSize(
              duration: duration,
              alignment: Alignment.topCenter,
              child: AnimatedSwitcher(
                duration: duration,
                layoutBuilder: (current, previous) =>
                    current ?? const SizedBox.shrink(),
                child: Column(
                  key: ValueKey(state.step),
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text(
                      [
                        'Where would you learn?',
                        'What excites you?',
                        'Make learning work for you.',
                      ][state.step],
                      style: const TextStyle(
                        fontSize: 21,
                        fontWeight: FontWeight.w800,
                        color: ink,
                      ),
                    ),
                    const SizedBox(height: 8),
                    Text(
                      [
                        'Tell us about your area and preferred campus.',
                        'Explore each course, then accept the skills you want to learn.',
                        'Tell us about your access, budget and availability.',
                      ][state.step],
                      style: const TextStyle(color: muted, height: 1.4),
                    ),
                    const SizedBox(height: 20),
                    if (state.step == 0) ...[
                      pair(
                        context,
                        dropdown(
                          context,
                          'district',
                          'District',
                          catalog('districts'),
                        ),
                        TextFormField(
                          initialValue: state.answers['town'],
                          maxLength: 100,
                          enabled: !state.busy,
                          decoration: const InputDecoration(
                            labelText: 'Town or village',
                            prefixIcon: Icon(Icons.place_outlined, size: 21),
                            hintText: 'Enter your town or village',
                            counterText: '',
                          ),
                          onChanged: (v) => bloc.add(AnswerChanged('town', v)),
                        ),
                      ),
                      const SizedBox(height: 18),
                      choice(context, 'mode', 'How would you like to learn?', {
                        'online': 'Online',
                        'physical': 'In person',
                        'hybrid': 'Both',
                      }),
                      const SizedBox(height: 18),
                      if (state.answers['mode'] != 'online')
                        dropdown(
                          context,
                          'campus',
                          'Preferred campus',
                          catalog('campuses')..remove('Not applicable'),
                        ),
                    ] else if (state.step == 1) ...[
                      LayoutBuilder(
                        builder: (context, c) => Wrap(
                          spacing: 10,
                          runSpacing: 10,
                          children: [
                            for (final course in catalog('courses').keys)
                              SizedBox(
                                width: c.maxWidth >= 460
                                    ? (c.maxWidth - 10) / 2
                                    : c.maxWidth,
                                child: Card(
                                  elevation: 0,
                                  color: state.courses.contains(course) ? const Color(0xffe4f5ef) : const Color(0xfff8fbfa),
                                  shape: RoundedRectangleBorder(
                                    borderRadius: BorderRadius.circular(14),
                                    side: BorderSide(color: state.courses.contains(course) ? teal : const Color(0xffdce7e4)),
                                  ),
                                  margin: EdgeInsets.zero,
                                  child: ListTile(
                                    leading: Icon(state.courses.contains(course)
                                        ? Icons.check_circle : Icons.school_outlined,
                                        color: teal),
                                    title: Text(((state.options['course_details'] as Map?)?[course] as Map?)?['label']?.toString() ?? course),
                                    subtitle: Text(state.courses.contains(course) ? 'Selected' : 'View course details'),
                                    trailing: const Icon(Icons.chevron_right),
                                    onTap: state.busy ? null : () async {
                                      final accepted = await Navigator.of(context).push<bool>(
                                        MaterialPageRoute(builder: (_) => CourseDetailPage(
                                          course: ((state.options['course_details'] as Map?)?[course] as Map?)?['label']?.toString() ?? course, content: ((state.options['course_details'] as Map?)?[course] as Map?)?['content']?.toString() ?? '', topics: (((state.options['course_details'] as Map?)?[course] as Map?)?['topics'] as List?)?.cast<String>(), selected: state.courses.contains(course))),
                                      );
                                      if (!context.mounted || accepted == null || bloc.isClosed) return;
                                      if (accepted != bloc.state.courses.contains(course)) {
                                        bloc.add(CourseToggled(course));
                                      }
                                    },
                                  ),
                                ),
                              ),
                          ],
                        ),
                      ),
                      const SizedBox(height: 12),
                      Text(
                        '${state.courses.length} selected',
                        style: const TextStyle(
                          color: teal,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                    ] else ...[
                      pair(
                        context,
                        dropdown(context, 'budget', 'Monthly tuition', {
                          'under200': 'Below M200',
                          '200-399': 'M200–399',
                          '400-599': 'M400–599',
                          '600-999': 'M600–999',
                          '1000+': 'M1,000 or more',
                          'unsure': 'Not sure',
                        }),
                        dropdown(context, 'schedule', 'Preferred schedule', {
                          'weekday': 'Weekdays',
                          'evening': 'Evenings',
                          'weekend': 'Weekends',
                          'flexible': 'Flexible',
                        }),
                      ),
                      const SizedBox(height: 12),
                      pair(
                        context,
                        dropdown(context, 'device', 'Device access', {
                          'computer': 'Computer',
                          'phone': 'Phone only',
                          'none': 'None',
                        }),
                        dropdown(context, 'internet', 'Internet access', {
                          'reliable': 'Reliable',
                          'limited': 'Limited',
                          'none': 'None',
                        }),
                      ),
                      const SizedBox(height: 12),
                      dropdown(context, 'readiness', 'When would you enrol?', {
                        'ready': 'When classes open',
                        'later': 'Later',
                        'exploring': 'Just exploring',
                      }),
                      const SizedBox(height: 12),
                      CheckboxListTile(
                        contentPadding: EdgeInsets.zero,
                        title: const Text(
                          'I agree to Ithute using my anonymous answers for school planning. This is not an admission application.',
                        ),
                        value: state.consent,
                        onChanged: state.busy
                            ? null
                            : (v) => bloc.add(ConsentChanged(v ?? false)),
                      ),
                    ],
                  ],
                ),
              ),
            ),
            if (state.error != null) ...[
              const SizedBox(height: 16),
              Semantics(
                liveRegion: true,
                child: Text(
                  state.error!,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
              ),
            ],
            const SizedBox(height: 24),
            Row(
              children: [
                if (state.step > 0) ...[
                  OutlinedButton(
                    onPressed: state.busy
                        ? null
                        : () => bloc.add(StepChanged(state.step - 1)),
                    child: const Text('Back'),
                  ),
                  const SizedBox(width: 10),
                ],
                Expanded(
                  child: FilledButton(
                    onPressed: state.busy
                        ? null
                        : () => bloc.add(
                            state.step == 2
                                ? const SurveySubmitted()
                                : StepChanged(state.step + 1),
                          ),
                    style: FilledButton.styleFrom(
                      padding: const EdgeInsets.symmetric(vertical: 18),
                    ),
                    child: state.busy
                        ? const SizedBox(
                            width: 20,
                            height: 20,
                            child: CircularProgressIndicator(
                              strokeWidth: 2,
                              color: Colors.white,
                            ),
                          )
                        : Text(
                            state.step == 2 ? 'Submit interest' : 'Continue',
                          ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 14),
            const Row(
              children: [
                Icon(Icons.verified_user_outlined, size: 17, color: muted),
                SizedBox(width: 8),
                Expanded(
                  child: Text(
                    'Anonymous survey. No payment required.',
                    style: TextStyle(color: muted, fontSize: 12),
                  ),
                ),
              ],
            ),
          ],
        ],
      ),
    );
  }
}

class Dashboard extends StatefulWidget {
  const Dashboard({super.key});
  @override
  State<Dashboard> createState() => _DashboardState();
}

class _DashboardState extends State<Dashboard> {
  int selected = 0;
  String period = 'daily';
  Future<void> chooseDates() async {
    final now = DateTime.now();
    final range = await showDateRangePicker(context: context,
      firstDate: DateTime(2020), lastDate: DateTime(now.year, now.month, now.day));
    if (!mounted || range == null) return;
    final cubit = context.read<DashboardCubit>();
    String day(DateTime d) => d.toIso8601String().substring(0,10);
    await cubit.refresh(scope: {...cubit.filters, 'start':day(range.start), 'end':day(range.end)});
  }
  Widget filters(BuildContext context, DashboardState state) {
    final cubit = context.read<DashboardCubit>();
    final scope = cubit.filters;
    return Wrap(spacing: 8, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
      OutlinedButton.icon(onPressed: state.loading ? null : chooseDates,
        icon: const Icon(Icons.date_range), label: Text(scope['start'] == null ? 'All dates' : "${scope['start']} – ${scope['end']}")),
      SizedBox(width: 220, child: DropdownButtonFormField<String>(
        key: ValueKey(scope['district']),
        initialValue: scope['district'] ?? '', isExpanded: true,
        decoration: const InputDecoration(labelText:'Research district'),
        items: [const DropdownMenuItem(value:'',child:Text('All districts')),
          for (final d in ContactDirectory.districts) DropdownMenuItem(value:d,child:Text(d))],
        onChanged: state.loading ? null : (v) {
          final next = {...scope};
          if (v == null || v.isEmpty) { next.remove('district'); } else { next['district'] = v; }
          cubit.refresh(scope: next);
        })),
      if (scope.isNotEmpty) TextButton(onPressed: state.loading ? null : () => cubit.refresh(scope: {}), child: const Text('Clear filters')),
    ]);
  }
  Widget trends(Map<String,dynamic> data) {
    final values = Map<String,dynamic>.from((data['trends'] as Map?)?[period] as Map? ?? {});
    final entries = values.entries.toList();
    final recent = entries.length > 12 ? entries.sublist(entries.length - 12) : entries;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Wrap(spacing:8, children: [
        for (final p in ['daily','weekly','monthly'])
          ChoiceChip(label:Text(p), selected:period==p, onSelected:(_) => setState(()=>period=p)),
      ]),
      const SizedBox(height:8),
      const Text('Latest 12 periods with responses (weeks start Monday).'),
      RankingCard(title:'Response trends', values:Map.fromEntries(recent), chronological:true),
    ]);
  }
  final scroll = ScrollController();
  static const sections = [
    ('Overview', Icons.dashboard_outlined, 'Key research indicators'),
    ('District analysis', Icons.map_outlined, 'Geographical demand across Lesotho'),
    ('Courses', Icons.school_outlined, 'Learning interests and access'),
    ('Student interest', Icons.groups_outlined, 'Readiness, affordability and schedules'),
    ('Campus planning', Icons.location_city_outlined, 'Campus ranking and site feasibility'),
    ('Contacts', Icons.contacts_outlined, 'Consenting prospective students'),
    ('Reports', Icons.description_outlined, 'Download research reports'),
    ('Survey Settings', Icons.settings_outlined, 'Manage course selections and learning topics'),
    ('Course Intakes', Icons.calendar_month_outlined, 'Manage formal registration periods and tuition'),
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
    LayoutBuilder(builder: (context, c) {
      final w = c.maxWidth >= 850 ? (c.maxWidth - 12) / 2 : c.maxWidth;
      return Wrap(spacing: 12, runSpacing: 12, children: [
        for (final item in items)
          SizedBox(width: w, child: RankingCard(title: item.$2,
            values: Map<String, dynamic>.from(data[item.$1] as Map? ?? {}))),
      ]);
    });

  Widget section(BuildContext context, Map<String, dynamic> data) {
    switch (selected) {
      case 0:
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          LayoutBuilder(
                  builder: (context, c) {
                    final cols = c.maxWidth >= 850
                        ? 3
                        : c.maxWidth >= 500
                        ? 2
                        : 1;
                    final w = (c.maxWidth - (cols - 1) * 12) / cols;
                    final ready = (data['ready_campus'] as Map? ?? {}).values
                        .fold<int>(0, (sum, v) => sum + (v as num).toInt());
                    return Wrap(
                      spacing: 12,
                      runSpacing: 12,
                      children: [
                        for (final item in [
                          ('Total responses', data['total'].toString()),
                          ('Contact opt-ins', (data['contact_opt_ins'] ?? 0).toString()),
                          ('Ready for campus', ready.toString()),
                          (
                            'Districts reached',
                            (data['district'] as Map? ?? {}).length.toString(),
                          ),
                        ])
                          SizedBox(
                            width: w,
                            child: Card(
                              child: Padding(
                                padding: const EdgeInsets.all(24),
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(
                                      item.$1,
                                      style: const TextStyle(color: muted),
                                    ),
                                    Text(
                                      item.$2,
                                      style: const TextStyle(
                                        fontSize: 36,
                                        fontWeight: FontWeight.w800,
                                        color: ink,
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                            ),
                          ),
                      ],
                    );
                  },
                ),
          const SizedBox(height: 16),
          const Text('Self-reported survey responses, not verified enrolments.',
            style: TextStyle(color: muted, fontSize: 12)),
          const SizedBox(height: 16),
          rankings(data, [('courses', 'Popular courses'), ('district', 'District demand')]),
          const SizedBox(height:16), trends(data),
        ]);
      case 1:
        return Column(children: [
          DistrictHeatmap(counts: Map<String,dynamic>.from(data['district'] as Map? ?? {})),
          const SizedBox(height: 16),
          rankings(data, [('district', 'District demand')]),
        ]);
      case 2:
        return rankings(data, [('courses', 'Popular courses'), ('mode', 'Learning preference'),
          ('device', 'Device access'), ('internet', 'Internet access')]);
      case 3:
        return rankings(data, [('readiness', 'Enrolment readiness'), ('budget', 'Monthly tuition'),
          ('schedule', 'Schedule')]);
      case 4:
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          rankings(data, [('ready_campus', 'Ready to attend campus'), ('campus', 'Preferred physical campuses')]),
          const CampusRanking(), const SiteAssessmentPanel(),
        ]);
      case 5:
        return const ContactDirectory();
      case 7:
        return const CourseSettings();
      case 8:
        return const IntakeSettings();
      default:
        return Wrap(spacing: 12, runSpacing: 8, children: [
                  for (final kind in ['pdf', 'xlsx'])
                    OutlinedButton.icon(
                      icon: const Icon(Icons.download),
                      label: Text('Download ${kind.toUpperCase()}'),
                      onPressed: () async {
                        try {
                          if (await launchUrl(Uri.base.resolve('/api/market-research/reports/$kind${context.read<DashboardCubit>().filterQuery}'), webOnlyWindowName: '_blank')) return;
                        } catch (_) {}
                        if (context.mounted) ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Could not open report download.')));
                      },
                    ),
                ]);
    }
  }

  @override
  Widget build(BuildContext context) => BlocBuilder<DashboardCubit, DashboardState>(
    builder: (context, state) => LayoutBuilder(builder: (context, c) {
      final wide = c.maxWidth >= 900;
      final content = Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (!wide) Padding(
          padding: const EdgeInsets.fromLTRB(14, 12, 14, 0),
          child: DropdownButtonFormField<int>(
            initialValue: selected,
            isExpanded: true,
            decoration: const InputDecoration(labelText: 'Dashboard section'),
            items: [for (var i = 0; i < sections.length; i++)
              DropdownMenuItem(value: i, child: Text(sections[i].$1))],
            onChanged: (value) { if (value != null) select(value); },
          ),
        ),
        Expanded(child: SingleChildScrollView(
          controller: scroll,
          padding: EdgeInsets.all(wide ? 28 : 14),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Text(sections[selected].$1, style: const TextStyle(fontSize: 30,
              fontWeight: FontWeight.w800, color: ink)),
            const SizedBox(height: 6),
            Text(sections[selected].$3, style: const TextStyle(color: muted)),
            if (!wide || defaultTargetPlatform == TargetPlatform.android || defaultTargetPlatform == TargetPlatform.iOS) const Padding(padding: EdgeInsets.only(top:8),child:Text('Read-only dashboard. Use a computer to make changes.')),
            const SizedBox(height: 16),
            Wrap(spacing: 8, runSpacing: 8, children: [
              OutlinedButton.icon(onPressed: state.loading ? null :
                () => context.read<DashboardCubit>().refresh(),
                icon: const Icon(Icons.refresh), label: const Text('Refresh')),
              TextButton.icon(onPressed: () => launchUrl(Uri.base.resolve('/research/admin.html'),
                webOnlyWindowName: '_self'), icon: const Icon(Icons.manage_accounts_outlined),
                label: const Text('Account / sign out')),
            ]),
            const SizedBox(height: 12),
            if (selected != 5 && selected < 7) ...[filters(context,state), const SizedBox(height:12)],
            if (selected == 4) const Text('Demand charts use selected filters; site assessments and campus recommendations use all-time data.'),
            if (state.loading) const LinearProgressIndicator(),
            if (state.error != null) Padding(padding: const EdgeInsets.all(12), child: Text(state.error!)),
            if (state.summary != null) section(context, state.summary!),
          ]),
        )),
      ]);
      if (!wide) return content;
      return Row(children: [
        NavigationRail(
          extended: true, minExtendedWidth: 224,
          selectedIndex: selected, onDestinationSelected: select,
          backgroundColor: Colors.white,
          destinations: [for (final item in sections)
            NavigationRailDestination(icon: Icon(item.$2), label: Text(item.$1))],
        ),
        const VerticalDivider(width: 1),
        Expanded(child: content),
      ]);
    }),
  );
}

class RankingCard extends StatelessWidget {
  const RankingCard({super.key, required this.title, required this.values, this.chronological = false});
  final String title;
  final Map<String, dynamic> values;
  final bool chronological;
  @override
  Widget build(BuildContext context) {
    final entries = values.entries.toList()
      ..sort((a, b) => chronological ? a.key.compareTo(b.key) : (b.value as num).compareTo(a.value as num));
    final max = entries.fold<double>(1, (m,e) => (e.value as num) > m ? (e.value as num).toDouble() : m);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              title,
              style: const TextStyle(
                fontSize: 18,
                fontWeight: FontWeight.w700,
                color: ink,
              ),
            ),
            const SizedBox(height: 16),
            if (entries.isEmpty) const Text('No responses yet.'),
            for (final e in entries) ...[
              Row(
                children: [
                  Expanded(child: Text(e.key)),
                  Text(
                    e.value.toString(),
                    style: const TextStyle(fontWeight: FontWeight.w700),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              TweenAnimationBuilder<double>(
                duration: MediaQuery.disableAnimationsOf(context)
                    ? Duration.zero
                    : const Duration(milliseconds: 450),
                tween: Tween(
                  begin: 0,
                  end: max <= 0 ? 0 : (e.value as num) / max,
                ),
                builder: (context, value, _) => LinearProgressIndicator(
                  value: value,
                  borderRadius: BorderRadius.circular(8),
                  minHeight: 7,
                  backgroundColor: const Color(0xffe4edeb),
                ),
              ),
              const SizedBox(height: 12),
            ],
          ],
        ),
      ),
    );
  }
}
