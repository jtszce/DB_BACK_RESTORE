// Command db_back_restore exports or restores openGauss / PostgreSQL-compatible databases
// by invoking gs_dump/gsql (preferred) or pg_dump/psql when present on PATH.
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

func main() {
	if err := run(); err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		os.Exit(1)
	}
}

func run() error {
	if len(os.Args) < 2 {
		return usageError()
	}
	switch os.Args[1] {
	case "export":
		return runExport(os.Args[2:])
	case "restore":
		return runRestore(os.Args[2:])
	case "-h", "--help", "help":
		return usageError()
	default:
		return fmt.Errorf("unknown subcommand %q (use export or restore)", os.Args[1])
	}
}

type connFlags struct {
	host     string
	port     string
	user     string
	database string
	password string
	schema   string
	tables   string
}

func (c *connFlags) register(fs *flag.FlagSet) {
	fs.StringVar(&c.host, "host", "127.0.0.1", "server host")
	fs.StringVar(&c.port, "port", "5432", "server port")
	fs.StringVar(&c.user, "user", "envision", "database user")
	fs.StringVar(&c.database, "database", "envision", "database name")
	fs.StringVar(&c.password, "password", "", "password (prefer env PGPASSWORD)")
	fs.StringVar(&c.schema, "schema", "prjdb", "schema to dump (-n for gs_dump/pg_dump)")
	fs.StringVar(&c.tables, "tables", "", "optional comma-separated table names in -schema (adds repeated -t schema.table)")
}

func (c *connFlags) envPassword() string {
	if c.password != "" {
		return c.password
	}
	return os.Getenv("PGPASSWORD")
}

func usageError() error {
	const msg = `Usage:
  db_back_restore export  [connection flags] -o <file.sql>
  db_back_restore restore [connection flags] -f <file.sql>

Uses gs_dump + gsql (openGauss) if found on PATH, otherwise pg_dump + psql.
Output is plain SQL (-F p), suitable for gsql/psql -f restore.

Connection flags:
  -host string      (default 127.0.0.1)
  -port string      (default 5432)
  -user string      (default envision)
  -database string  (default envision)
  -password string  optional; if empty, reads PGPASSWORD env
  -schema string    (default prjdb)  full schema export unless -tables is set
  -tables string    optional comma-separated bare table names under -schema

Export-only flags:
  -no-owner         (default true)  pass --no-owner to dump tool
  -no-privileges    (default true)  pass --no-privileges to dump tool

Examples:
  set PGPASSWORD=YourSecret
  db_back_restore export -o prjdb_full.sql
  db_back_restore export -tables account,role -o subset.sql
  db_back_restore restore -f prjdb_full.sql

Note: legacy MySQL .dmp files are not compatible with openGauss; use this tool
for new backups from openGauss only.

Restore: psql uses --single-transaction; gsql runs the script file directly.
`
	return errors.New(strings.TrimSpace(msg))
}

func runExport(args []string) error {
	fs := flag.NewFlagSet("export", flag.ContinueOnError)
	var outPath string
	var noOwner, noPriv bool
	fs.StringVar(&outPath, "o", "", "output SQL file (required)")
	fs.BoolVar(&noOwner, "no-owner", true, "omit object ownership (recommended for restore elsewhere)")
	fs.BoolVar(&noPriv, "no-privileges", true, "omit GRANT/REVOKE (recommended for restore elsewhere)")
	c := &connFlags{}
	c.register(fs)
	if err := fs.Parse(args); err != nil {
		return err
	}
	if outPath == "" {
		return errors.New("export requires -o <output.sql>")
	}
	if len(splitCommaTables(c.tables)) > 0 && strings.TrimSpace(c.schema) == "" {
		return errors.New("export with -tables requires -schema")
	}
	outPath = filepath.Clean(outPath)

	dump, kind, err := pickDumpTool()
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Hour)
	defer cancel()

	cmdArgs := dumpArgs(kind, dump, c, outPath, noOwner, noPriv)
	cmd := exec.CommandContext(ctx, cmdArgs[0], cmdArgs[1:]...)
	cmd.Env = append(os.Environ(), dumpEnv(c)...)
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	if err := cmd.Run(); err != nil {
		return fmt.Errorf("%s: %w", dump, err)
	}
	fmt.Printf("export finished: %s (%s)\n", outPath, kind)
	return nil
}

func runRestore(args []string) error {
	fs := flag.NewFlagSet("restore", flag.ContinueOnError)
	var inPath string
	fs.StringVar(&inPath, "f", "", "input SQL file (required)")
	c := &connFlags{}
	c.register(fs)
	if err := fs.Parse(args); err != nil {
		return err
	}
	if inPath == "" {
		return errors.New("restore requires -f <input.sql>")
	}
	inPath = filepath.Clean(inPath)
	if _, err := os.Stat(inPath); err != nil {
		return fmt.Errorf("input file: %w", err)
	}

	sqlTool, kind, err := pickSQLClient()
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Hour)
	defer cancel()

	cmdArgs := restoreArgs(kind, sqlTool, c, inPath)
	cmd := exec.CommandContext(ctx, cmdArgs[0], cmdArgs[1:]...)
	cmd.Env = append(os.Environ(), dumpEnv(c)...)
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	if err := cmd.Run(); err != nil {
		return fmt.Errorf("%s: %w", sqlTool, err)
	}
	fmt.Printf("restore finished: %s (%s)\n", inPath, kind)
	return nil
}

func dumpEnv(c *connFlags) []string {
	pw := c.envPassword()
	if pw == "" {
		return nil
	}
	return []string{"PGPASSWORD=" + pw}
}

type toolKind int

const (
	kindOpenGauss toolKind = iota
	kindPostgres
)

func pickDumpTool() (exe string, kind toolKind, err error) {
	if p, e := exec.LookPath("gs_dump"); e == nil {
		return p, kindOpenGauss, nil
	}
	if p, e := exec.LookPath("gs_dump.exe"); e == nil {
		return p, kindOpenGauss, nil
	}
	if p, e := exec.LookPath("pg_dump"); e == nil {
		return p, kindPostgres, nil
	}
	if p, e := exec.LookPath("pg_dump.exe"); e == nil {
		return p, kindPostgres, nil
	}
	return "", 0, errors.New("neither gs_dump nor pg_dump found on PATH; install openGauss or PostgreSQL client tools")
}

func pickSQLClient() (exe string, kind toolKind, err error) {
	if p, e := exec.LookPath("gsql"); e == nil {
		return p, kindOpenGauss, nil
	}
	if p, e := exec.LookPath("gsql.exe"); e == nil {
		return p, kindOpenGauss, nil
	}
	if p, e := exec.LookPath("psql"); e == nil {
		return p, kindPostgres, nil
	}
	if p, e := exec.LookPath("psql.exe"); e == nil {
		return p, kindPostgres, nil
	}
	return "", 0, errors.New("neither gsql nor psql found on PATH; install openGauss or PostgreSQL client tools")
}

func dumpArgs(kind toolKind, dump string, c *connFlags, out string, noOwner, noPriv bool) []string {
	args := []string{
		dump,
		"-h", c.host,
		"-p", c.port,
		"-U", c.user,
		"-d", c.database,
		"-F", "p",
		"-f", out,
	}
	tables := splitCommaTables(c.tables)
	if len(tables) > 0 {
		for _, t := range tables {
			args = append(args, "-t", c.schema+"."+t)
		}
	} else if c.schema != "" {
		args = append(args, "-n", c.schema)
	}
	if noOwner {
		args = append(args, "--no-owner")
	}
	if noPriv {
		// gs_dump/pg_dump: --no-privileges
		args = append(args, "--no-privileges")
	}
	_ = kind // gs_dump mirrors pg_dump for these flags in supported versions
	return args
}

func restoreArgs(kind toolKind, sqlTool string, c *connFlags, inPath string) []string {
	switch kind {
	case kindOpenGauss:
		return []string{
			sqlTool,
			"-h", c.host,
			"-p", c.port,
			"-U", c.user,
			"-d", c.database,
			"-f", inPath,
		}
	default:
		return []string{
			sqlTool,
			"-h", c.host,
			"-p", c.port,
			"-U", c.user,
			"-d", c.database,
			"-v", "ON_ERROR_STOP=1",
			"--single-transaction",
			"-f", inPath,
		}
	}
}

func splitCommaTables(s string) []string {
	if strings.TrimSpace(s) == "" {
		return nil
	}
	parts := strings.Split(s, ",")
	var out []string
	for _, p := range parts {
		p = strings.TrimSpace(p)
		if p != "" {
			out = append(out, p)
		}
	}
	return out
}
