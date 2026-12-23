from __future__ import annotations

import os
import re
from typing import List, Tuple

RESERVED_CMAKE_CTEST = {
    "all", "clean", "edit_cache", "help", "install", "list_install_components", "package",
    "package_source", "rebuild_cache", "test",
}
RESERVED_CXX_NAMESPACE = {
    "alignas", "alignof", "and", "and_eq", "asm", "auto", "bitand", "bitor", "bool", "break", "case",
    "catch", "char", "char8_t", "char16_t", "char32_t", "class", "compl", "concept", "const",
    "consteval", "constexpr", "constinit", "const_cast", "continue", "contract_assert", "co_await",
    "co_return", "co_yield", "decltype", "default", "delete", "do", "double", "dynamic_cast", "else",
    "enum", "explicit", "export", "extern", "false", "float", "for", "friend", "goto", "if", "inline",
    "int", "long", "mutable", "namespace", "new", "noexcept", "not", "not_eq", "nullptr", "operator",
    "or", "or_eq", "private", "protected", "public", "register", "reinterpret_cast", "requires",
    "return", "short", "signed", "sizeof", "static", "static_assert", "static_cast", "struct",
    "switch", "template", "this", "thread_local", "throw", "true", "try", "typedef", "typeid",
    "typename", "union", "unsigned", "using", "virtual", "void", "volatile", "wchar_t", "while", "xor",
    "xor_eq", "std", "posix", "main",
}
RESERVED_MACROS = {"linux", "unix", "i386", "sun", "vax", "mips", "sparc", "hpux"}
# windows.h (or a header it takes along) makes these words disappear
WINDOWS_MACROS = {"near", "far", "small", "hyper", "interface", "cdecl", "pascal"}
# if(off) is false in CMake, whatever a variable of the same name holds
CMAKE_FALSE = {"off", "no", "ignore", "notfound"}
# target_link_libraries() reads these as something else than a target
LINK_KEYWORDS = {"debug", "optimized", "general"}
# .gitignore leaves these folders out wherever they are, src/<name>/ too
IGNORED_FOLDERS = {"build", "stage", "release"}
# Targets the kit makes next to the project's own: <name>::options ...
KIT_TARGETS = {"options", "warnings", "codegen"}
# libNAME.so of the C library itself: musl's loader (Alpine) never opens another one of that name
C_LIBRARIES = {"dl", "pthread", "rt", "util", "xnet"}
RESERVED_WINDOWS = {"con", "prn", "aux", "nul"} | {f"com{n}" for n in range(10)} | {f"lpt{n}" for n in range(10)}
KIT_CODE = (".cmake", ".in", ".sh", ".py", ".conf")
# Modules that list the names of other programs and systems, which no project's files use.
KIT_DATA = ("names.py", "shells.py", "systems.py")
COMMENT = re.compile(rb"\s*(?://|#(?!\s*(?:include|define|undef|if|el|endif|pragma|error)))")

# What the C library declares outside std, which any C++ header can bring along
# (glibc's, the BSDs', macOS' and Windows' UCRT): 'namespace time' next to
# time() does not compile. Taken from the compilers themselves.
C_MATH = frozenset("""
acos acosh asin asinh atan atan2 atanh canonicalize cbrt ceil copysign cos cosh drem erf erfc exp exp10 exp2 expm1
fabs fdim finite floor fma fmax fmaximum fmaximum_mag fmaximum_mag_num fmaximum_num fmaxmag fmin fminimum fminimum_mag
fminimum_mag_num fminimum_num fminmag fmod frexp fromfp fromfpx gamma getpayload hypot ilogb isinf isnan j0 j1 jn
ldexp lgamma llogb llrint llround log log10 log1p log2 logb lrint lround modf nan nearbyint nextafter nextdown
nexttoward nextup pow remainder remquo rint round roundeven scalb scalbln scalbn setpayload setpayloadsig significand
sin sincos sinh sqrt tan tanh tgamma totalorder totalordermag trunc ufromfp ufromfpx y0 y1 yn
""".split())  # also with f, l, f32, f64x ... at the end
C_LIBRARY = frozenset("""
a64l abort abs access acct adjtime alarm aligned_alloc alloca arc4random arc4random_buf arc4random_uniform asctime
asctime_r asctime_s asprintf at_quick_exit atexit atof atoi atol atoll basename bcmp bcopy bind_textdomain_codeset
bindtextdomain brk bsearch bsearch_s btowc bzero c16rtomb c32rtomb c8rtomb calloc canonicalize_file_name cgetcap
cgetclose cgetent cgetfirst cgetmatch cgetnext cgetnum cgetset cgetstr cgetustr chdir chown chroot clearenv clearerr
clearerr_s clearerr_unlocked clock clock_adjtime clock_getcpuclockid clock_getres clock_gettime clock_nanosleep
clock_settime clone close close_range closefrom confstr copy_file_range crypt ctermid ctime ctime_r ctime_s cuserid
daddl daemon daylight dcgettext dcngettext ddivl devname dfmal dgettext difftime digittoint div dmull dngettext
dprintf drand48 drand48_data drand48_r dsqrtl dsubl dup dup2 dup3 duplocale dysize eaccess ecvt ecvt_r endusershell
environ erand48 erand48_r errno euidaccess execl execle execlp execv execve execveat execvp execvpe exit
explicit_bzero faccessat fadd faddl fchdir fchown fchownat fclose fcloseall fcvt fcvt_r fd_mask fd_set fdatasync fdiv
fdivl fdopen feclearexcept fedisableexcept feenableexcept fegetenv fegetexcept fegetexceptflag fegetmode fegetround
feholdexcept feof feof_unlocked feraiseexcept ferror ferror_unlocked fesetenv fesetexcept fesetexceptflag fesetmode
fesetround fetestexcept fetestexceptflag feupdateenv fexecve fflush fflush_unlocked ffma ffmal ffs ffsl ffsll fgetc
fgetc_unlocked fgetchar fgetln fgetpos fgetpos64 fgets fgets_unlocked fgetwc fgetwc_unlocked fgetws fgetws_unlocked
fileno fileno_unlocked flockfile fls flsl flsll flushall fmemopen fmul fmull fopen fopen64 fopen_s fopencookie fork
fpathconf fpclassify fprintf fprintf_s fpurge fputc fputc_unlocked fputchar fputs fputs_unlocked fputwc
fputwc_unlocked fputws fputws_unlocked fread fread_s fread_unlocked free freelocale freopen freopen64 freopen_s fscanf
fscanf_s fseek fseeko fseeko64 fsetpos fsetpos64 fsqrt fsqrtl fstat64 fsub fsubl fsync ftell ftello ftello64 ftime
ftruncate ftruncate64 ftrylockfile funlockfile funopen futimes futimesat fwide fwprintf fwprintf_s fwrite
fwrite_unlocked fwscanf fwscanf_s gcvt get_current_dir_name get_s getbsize getc getc_unlocked getchar getchar_unlocked
getcpu getcwd getdate getdate_err getdate_r getdelim getdomainname getdtablesize getegid getentropy getenv getenv_s
geteuid getgid getgroups gethostid gethostname getitimer getline getloadavg getlogin getlogin_r getmode getopt
getpagesize getpass getpgid getpgrp getpid getppid getprogname getpt getresgid getresuid gets gets_s getsid getsubopt
gettext gettid gettimeofday getuid getusershell getw getwc getwc_unlocked getwchar getwchar_unlocked getwd gmtime
gmtime_r gmtime_s grantpt group_member gsignal heapsort imaxabs imaxdiv index initstate initstate_r is_wctype isalnum
isalnum_l isalpha isalpha_l isascii isatty isblank isblank_l iscanonical iscntrl iscntrl_l iscsym iscsymf isctype
isdigit isdigit_l iseqsig isfinite isgraph isgraph_l isgreater isgreaterequal ishexnumber isideogram isleadbyte isless
islessequal islessgreater islower islower_l isnormal isnumber isphonogram isprint isprint_l ispunct ispunct_l isrune
issetugid issignaling isspace isspace_l isspecial isunordered isupper isupper_l iswalnum iswalnum_l iswalpha
iswalpha_l iswascii iswblank iswblank_l iswcntrl iswcntrl_l iswctype iswctype_l iswdigit iswdigit_l iswgraph
iswgraph_l iswlower iswlower_l iswprint iswprint_l iswpunct iswpunct_l iswspace iswspace_l iswupper iswupper_l
iswxdigit iswxdigit_l isxdigit isxdigit_l iszero itimerspec itimerval itoa jmp_buf jrand48 jrand48_r kill killpg l64a
labs lchown lcong48 lcong48_r lconv ldiv lerp lgamma_r lgammaf_r lgammal_r link linkat llabs lldiv localeconv
localeinfo_struct localtime localtime_r localtime_s lockf longjmp lrand48 lrand48_r lseek lseek64 ltoa lutimes malloc
math_errhandling matherr mblen mbrlen mbrtoc16 mbrtoc32 mbrtoc8 mbrtowc mbsinit mbsnrtowcs mbsrtowcs mbsrtowcs_s
mbstowcs mbstowcs_s mbtowc memccpy memchr memcmp memcpy memcpy_s memfrob memicmp memmem memmove memmove_s mempcpy
memrchr memset mergesort mingw_getsp mingw_gettimeofday mkdtemp mkostemp mkostemp64 mkostemps mkostemps64 mkstemp
mkstemp64 mkstemps mkstemps64 mktemp mktime mrand48 mrand48_r nanosleep newlocale ngettext nice nrand48 nrand48_r
obstack obstack_printf obstack_vprintf on_exit onexit open_memstream open_wmemstream optarg opterr optind optopt
pathconf pause pclose perror pipe pipe2 popen posix_memalign posix_openpt pread pread64 printf printf_s profil
program_invocation_name program_invocation_short_name pselect psiginfo psignal psort pthreadlocinfo pthreadmbcinfo
ptsname ptsname_r putc putc_unlocked putchar putchar_unlocked putenv puts putw putwc putwc_unlocked putwchar
putwchar_unlocked pwrite pwrite64 qecvt qecvt_r qfcvt qfcvt_r qgcvt qsort qsort_r qsort_s quick_exit radixsort raise
rand rand_r random random_data random_r rawmemchr read readlink readlinkat realloc reallocarray reallocf realpath
remove rename renameat renameat2 revoke rewind rindex rmdir rmtmp rpmatch sa_handler sa_sigaction sbrk scanf scanf_s
sched_get_priority_max sched_get_priority_min sched_getaffinity sched_getcpu sched_getparam sched_getscheduler
sched_param sched_priority sched_rr_get_interval sched_setaffinity sched_setparam sched_setscheduler sched_yield
secure_getenv seed48 seed48_r select sem_clockwait sem_close sem_destroy sem_getvalue sem_init sem_open sem_post
sem_timedwait sem_trywait sem_unlink sem_wait setbuf setbuffer setdomainname setegid setenv seteuid setgid sethostid
sethostname setitimer setjmp setlinebuf setlocale setlogin setmode setns setpgid setpgrp setprogname setregid
setresgid setresuid setreuid setsid setstate setstate_r settimeofday setuid setusershell setvbuf si_addr si_addr_lsb
si_arch si_band si_call_addr si_fd si_int si_lower si_overrun si_pid si_pkey si_ptr si_status si_stime si_syscall
si_timerid si_uid si_upper si_utime si_value sigabbrev_np sigaction sigaddset sigaltstack sigandset sigblock
sigcontext sigdelset sigdescr_np sigemptyset sigev_notify_attributes sigev_notify_function sigevent sigfillset
siggetmask sighold sigignore siginterrupt sigisemptyset sigismember sigjmp_buf siglongjmp signal signbit signgam
sigorset sigpause sigpending sigprocmask sigqueue sigrelse sigreturn sigset sigsetmask sigstack sigsuspend
sigtimedwait sigval sigwait sigwaitinfo sleep snprintf snwprintf sprintf sprintf_s sradixsort srand srand48 srand48_r
sranddev srandom srandom_r srandomdev sscanf sscanf_s ssignal stat stat64 stderr stdin stdout stpcpy stpncpy
strcasecmp strcasecmp_l strcasestr strcat strcat_s strchr strchrnul strcmp strcmpi strcoll strcoll_l strcpy strcpy_s
strcspn strdup strerror strerror_l strerror_r strerror_s strerrordesc_np strerrorname_np strfromd strfromf strfroml
strfry strftime strftime_l stricmp strlcat strlcpy strlen strlwr strlwr_l strmode strncasecmp strncasecmp_l strncat
strncat_s strncmp strncpy strncpy_s strndup strnicmp strnlen strnlen_s strnset strnstr strpbrk strptime strptime_l
strrchr strrev strsep strset strsignal strspn strstr strtod strtod_l strtof strtof_l strtoimax strtok strtok_r
strtok_s strtol strtol_l strtold strtold_l strtoll strtoll_l strtonum strtoq strtoul strtoul_l strtoull strtoull_l
strtoumax strtouq strupr strverscmp strxfrm strxfrm_l swab swprintf swprintf_s swscanf swscanf_s symlink symlinkat
sync syncfs sys_errlist sys_nerr syscall sysconf system sysv_signal tcgetpgrp tcsetpgrp tempnam textdomain tgkill
threadlocaleinfostruct threadlocinfo threadmbcinfostruct time timeb timegm timelocal timer_create timer_delete
timer_getoverrun timer_gettime timer_settime timespec timespec_get timespec_getres timeval timex timezone
timingsafe_bcmp tm tmpfile tmpfile64 tmpfile_s tmpnam tmpnam_r tmpnam_s toascii tolower tolower_l toupper toupper_l
towctrans towctrans_l towlower towlower_l towupper towupper_l truncate truncate64 ttyname ttyname_r ttyslot tzname
tzset u_char u_int u_long u_short ualarm uint ulong ultoa undelete ungetc ungetwc unlink unlinkat unlockpt unsetenv
unshare uselocale ushort usleep utimes va_list valloc vasprintf vdprintf vfork vfprintf vfprintf_s vfscanf vfscanf_s
vfwprintf vfwprintf_s vfwscanf vfwscanf_s vhangup vprintf vprintf_s vscanf vscanf_s vsnprintf vsnprintf_s vsnwprintf
vsprintf vsprintf_s vsscanf vsscanf_s vswprintf vswprintf_s vswscanf vswscanf_s vwprintf vwprintf_s vwscanf vwscanf_s
wait wait3 wait4 waitid waitpid wcpcpy wcpncpy wcrtomb wcrtomb_s wcscasecmp wcscasecmp_l wcscat wcscat_s wcschr
wcschrnul wcscmp wcscoll wcscoll_l wcscpy wcscpy_s wcscspn wcsdup wcsftime wcsftime_l wcsicmp wcsicoll wcslcat wcslcpy
wcslen wcslwr wcsncasecmp wcsncasecmp_l wcsncat wcsncat_s wcsncmp wcsncpy wcsncpy_s wcsnicmp wcsnlen wcsnlen_s
wcsnrtombs wcsnset wcspbrk wcsrchr wcsrev wcsrtombs wcsrtombs_s wcsset wcsspn wcsstr wcstod wcstod_l wcstof wcstof_l
wcstoimax wcstok wcstok_s wcstol wcstol_l wcstold wcstold_l wcstoll wcstoll_l wcstombs wcstombs_s wcstoq wcstoul
wcstoul_l wcstoull wcstoull_l wcstoumax wcstouq wcsupr wcswcs wcswidth wcsxfrm wcsxfrm_l wctob wctomb wctomb_s wctrans
wctrans_l wctype wctype_l wcwidth wmemchr wmemcmp wmemcpy wmemcpy_s wmemmove wmemmove_s wmempcpy wmemset wpopen
wprintf wprintf_s write wscanf wscanf_s zopen
""".split())


# Signs CMake or Ninja read as something else, in the path of a project.
PATH_SIGNS = {";": "';' (it separates CMake's lists)", '"': "'\"' (CMake's quoting)",
              "<": "'<' (CMake's generator expressions)", ">": "'>' (CMake's generator expressions)",
              "|": "'|' (Ninja's build files)", "\n": "a line break", "\r": "a line break"}
if os.sep != "\\":
    PATH_SIGNS["\\"] = "'\\' (CMake's quoting)"


def path_problem(path: str) -> str:
    """Why CMake can't build a project in this folder, or ''."""
    found = [what for sign, what in PATH_SIGNS.items() if sign in path]
    if found:
        return f"CMake can't build in a folder with {found[0]} in its path: {path}"
    if network_folder(path):
        return f"Windows' cmd, which every build starts, can't work in a network folder without a drive letter: {path}"
    return ""


def network_folder(path: str, windows: bool = os.name == "nt") -> str:
    """The \\\\server\\share a Windows path starts with, or ''."""
    found = re.match(r"[\\/]{2}(?![?.][\\/])[^\\/]+[\\/][^\\/]+", path) if windows else None
    return found.group(0) if found else ""


def path_fixes(path: str, windows: bool = os.name == "nt") -> List[str]:
    """What to do about a path_problem()."""
    share = network_folder(path, windows).replace("/", "\\")
    if not share:
        return ["rename that folder, or move the project to another one"]
    if re.match(r"\\\\wsl(?:\$|\.localhost)\\", share, re.IGNORECASE):
        return ["run pk inside WSL: this folder is on its disk    (wsl, then cd to the project)"]
    return [f"net use P: {share}    (gives the share a drive letter; then cd P:{path[len(share):]})"]


def in_c_library(name: str) -> bool:
    return name in C_LIBRARY or name.startswith("pthread_") or name.endswith("_t") or \
        name in C_MATH or re.sub(r"(?:f|l|b?f(?:16|32|64|128)x?)$", "", name) in C_MATH


def problem(name: str) -> str:
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,100}", name):
        return f"'{name}' must match [a-z][a-z0-9_]+ (2-101 characters), it is also the C++ namespace"
    if "__" in name:
        return f"'{name}' cannot contain '__', reserved by C++"
    if name in RESERVED_CMAKE_CTEST:
        return f"'{name}' is a reserved CMake/CTest target name"
    if name in CMAKE_FALSE:
        return f"'{name}' means false in CMake"
    if name in RESERVED_CXX_NAMESPACE or re.fullmatch(r"std[0-9]+", name):
        return f"'{name}' is a reserved C++ keyword or namespace name"
    if name in RESERVED_MACROS:
        return f"'{name}' is a macro GCC/Clang predefine in GNU modes"
    if name in RESERVED_WINDOWS:
        return f"'{name}' is a reserved Windows device name"
    if name in WINDOWS_MACROS:
        return f"'{name}' is a macro of windows.h"
    if name in LINK_KEYWORDS:
        return f"'{name}' is a keyword of CMake's target_link_libraries()"
    if name in IGNORED_FOLDERS:
        return f"'{name}' is a folder git ignores (.gitignore), so src/{name}/ would never be committed"
    if name in KIT_TARGETS:
        return f"'{name}' is a target the kit makes itself (NAME::{name})"
    if name in C_LIBRARIES:
        return f"'{name}' is a library of the C library's own (-l{name}), so programs would not find yours"
    if in_c_library(name):
        return f"'{name}' is a name of the C library, which a C++ namespace can't have too"
    return ""


def name_forms(name: str) -> List[str]:
    return [name.upper(), name[:1].upper() + name[1:], name]


def name_pattern(name: str) -> "re.Pattern[bytes]":
    upper, title, lower = (re.escape(form.encode()) for form in name_forms(name))
    forms = upper + rb"(?![A-Za-z0-9])|" + title + rb"(?![a-z0-9])|" + lower + rb"(?![a-z0-9])"
    return re.compile(rb"(?<![A-Za-z0-9_])(_*)(" + forms + rb")")


def template_folder(kit_root: str) -> str:
    """The files a new project gets, next to the kit of an installed QCDX or
    in its repository; '' when only the project's own kit is here."""
    for folder in (os.path.join(kit_root, "template"), os.path.join(os.path.dirname(kit_root), "template")):
        if kit_root and os.path.isfile(os.path.join(folder, "CMakePresets.json")):
            return folder
    return ""


def _lines_with(pattern: "re.Pattern[bytes]", top: str, suffixes: Tuple[str, ...] = ()) -> List[str]:
    """The lines of code, not of comments or documents, that `pattern` is in."""
    found = []
    for directory, dirs, files in os.walk(top):
        dirs[:] = sorted(d for d in dirs if d not in ("build", "__pycache__"))
        for file_name in sorted(files):
            path = os.path.join(directory, file_name)
            if (suffixes and not file_name.endswith(suffixes)) or file_name in KIT_DATA or \
                    file_name.endswith(".md") or os.path.islink(path):
                continue
            try:
                with open(path, "rb") as file:
                    data = file.read()
            except OSError:
                continue
            if b"\0" in data or not pattern.search(data):
                continue
            for number, line in enumerate(data.splitlines(), 1):
                if pattern.search(line) and not COMMENT.match(line):
                    text = line.decode("utf-8", "replace").strip()
                    found.append(f"{path.replace(os.sep, '/')}:{number}: {text[:100]}")
    return found


def kit_uses(name: str, kit: str, template: str = "") -> List[str]:
    """The lines where the name is a word of QCDX's own, so a project's files
    can have it without meaning the project: in the files a new project gets
    (`template`), and as a keyword of the kit's CMake functions. Without the
    template any word of the kit's code counts, which is more than needed."""
    if not template:
        return _lines_with(name_pattern(name), kit, KIT_CODE)
    keyword = re.compile(rb"(?<![A-Za-z0-9_])" + re.escape(name.upper().encode()) + rb"(?![A-Za-z0-9])")
    return _lines_with(name_pattern(name), template) + _lines_with(keyword, kit, (".cmake",))
