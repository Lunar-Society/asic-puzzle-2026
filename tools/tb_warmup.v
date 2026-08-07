// Self-checking testbench for the warm-up design, simulated against the real
// sky130_fd_sc_hd behavioural cell models. Confirms the netlist implements
// S == (A + B == 496) using serial MSB-first loading, matching our Python sim.
`timescale 1ns/1ps
`default_nettype none

module tb;
  reg clk = 0, rst_n = 0, en = 0, A = 0, B = 0;
  wire S;

  adder_demo dut (.A(A), .B(B), .S(S), .clk(clk), .en(en), .rst_n(rst_n));

  always #5 clk = ~clk;

  integer i, errors = 0, tests = 0;

  task automatic load_check(input [7:0] a, input [7:0] b);
    reg exp;
    begin
      // reset pulse (async active-low reset on the flops)
      rst_n = 0; en = 0; A = 0; B = 0;
      @(negedge clk);
      @(negedge clk);
      rst_n = 1;
      en = 1;
      for (i = 7; i >= 0; i = i - 1) begin   // MSB first
        A = a[i]; B = b[i];
        @(negedge clk);                       // stable across next posedge
      end
      en = 0; A = 0; B = 0;
      #1;                                      // let comb settle
      exp = ((a + b) == 496) ? 1'b1 : 1'b0;
      tests = tests + 1;
      if (S !== exp) begin
        errors = errors + 1;
        $display("  FAIL A=%0d B=%0d  S=%b exp=%b", a, b, S, exp);
      end
    end
  endtask

  integer k;
  initial begin
    if ($test$plusargs("vcd")) begin
      $dumpfile("/tmp/tb_warmup.vcd");
      $dumpvars(0, tb);
    end
    // all 15 pairs with A+B==496
    for (k = 241; k <= 255; k = k + 1) load_check(k, 496 - k);
    // a spread of non-success pairs
    load_check(0, 0);
    load_check(255, 255);
    load_check(200, 100);
    load_check(240, 255);   // 495
    load_check(255, 242);   // 497
    load_check(248, 247);   // 495
    // pseudo-random sweep
    for (k = 0; k < 200; k = k + 1)
      load_check($random & 8'hff, $random & 8'hff);

    $display("icarus (real sky130 models): %0d tests, %0d errors -> %s",
             tests, errors, (errors == 0) ? "PASS" : "FAIL");
    $finish;
  end
endmodule

`default_nettype wire
